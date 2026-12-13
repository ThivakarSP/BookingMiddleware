import asyncio
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime, timezone
import os
from pathlib import Path
import time
import uuid

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from src.gateway import metrics
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from src.concurrency_controller.controller import run_controller_loop
from src.concurrency_controller.signal_collector import accumulator
from src.data.database import DATABASE_URL, SessionLocal, engine, is_sqlite
from src.data.models import AnomalyAlert, Base, Booking, FraudScore, ensure_schema_updates
from src.data.queue_client import queue_client_instance
from src.engine import state_store
from src.engine.booking_engine import BookingEngine
from src.engine.config_loader import load_domain_config
from src.gateway.auth import (
    get_db,
    get_domain_lock,
    require_admin,
    seed_default_users,
    set_session_factory,
    validate_jwt_configuration,
)
from src.gateway.middleware import _get_redis, rate_limiter
from src.gateway.request_schema import BookingRequest, BookingResponse
from src.gateway.routers_v1 import (
    admin_auth_router,
    admin_router,
    admin_stream_router,
    public_router,
)
from src.workers.booking_worker import run_queue_worker
from src.workers.main import run_hold_expiration_sweeper

# DB Setup (configured via src.data.database / DATABASE_URL)
EMBEDDED_WORKERS = os.getenv("EMBEDDED_WORKERS", "true").lower() == "true"
set_session_factory(SessionLocal)


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/metrics":
            return await call_next(request)
        start_time = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            elapsed = time.perf_counter() - start_time
            route = getattr(request.scope.get("route"), "path", "unmatched")
            method = request.method if request.method in {"GET","HEAD","POST","PUT","PATCH","DELETE","OPTIONS"} else "OTHER"
            metrics.HTTP.labels(method, route, str(status)).inc()
            metrics.LATENCY.labels(method, route).observe(elapsed)
            accumulator.record_request(elapsed * 1000, status >= 500)
        return response


# Load engines at import time so both lifespan and direct TestClient(app) work
ENGINES = {}
config_dir = Path("config/domains")
for filepath in sorted(config_dir.glob("*.yaml")):
    config = load_domain_config(filepath)
    metrics.domain_types[config.domain_name] = config.booking_type
    ENGINES[config.domain_name] = BookingEngine(config)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_jwt_configuration()
    if is_sqlite(engine):
        Base.metadata.create_all(bind=engine)
        ensure_schema_updates(engine)

    # Reset any cached async connections so lifespan/workers bind to the active loop
    queue_client_instance._connection = None
    queue_client_instance._publish_channel = None
    queue_client_instance._consume_channel = None
    queue_client_instance._redis_async = None

    db = SessionLocal()
    try:
        seed_default_users(db)
    finally:
        db.close()

    app.state.engines = ENGINES
    app.state.session_local = SessionLocal
    app.state.started_at = time.time()

    embedded = os.getenv("EMBEDDED_WORKERS", "true").lower() == "true"
    all_tasks = []
    if embedded:
        controller_task = asyncio.create_task(run_controller_loop(SessionLocal))

        WORKER_COUNT = max(1, int(os.getenv("WORKER_COUNT", "2")))
        worker_tasks = [
            asyncio.create_task(run_queue_worker(SessionLocal, ENGINES, i))
            for i in range(WORKER_COUNT)
        ]

        from src.workers.fraud_worker import run_fraud_worker
        fraud_worker_task = asyncio.create_task(run_fraud_worker(SessionLocal, ENGINES))

        from src.anomaly.detector import run_anomaly_detector
        anomaly_task = asyncio.create_task(run_anomaly_detector(SessionLocal))

        hold_sweeper_task = asyncio.create_task(run_hold_expiration_sweeper(SessionLocal))

        all_tasks = [
            controller_task,
            *worker_tasks,
            fraud_worker_task,
            anomaly_task,
            hold_sweeper_task,
        ]
        app.state.bg_tasks = {
            "aimd_controller": controller_task,
            **{f"booking_worker_{i}": t for i, t in enumerate(worker_tasks)},
            "fraud_worker": fraud_worker_task,
            "anomaly_detector": anomaly_task,
            "hold_sweeper": hold_sweeper_task,
        }
    else:
        app.state.bg_tasks = {}

    try:
        yield
    finally:
        for task in all_tasks:
            task.cancel()
        if all_tasks:
            await asyncio.gather(*all_tasks, return_exceptions=True)
        if queue_client_instance._connection and not queue_client_instance._connection.is_closed:
            await queue_client_instance._connection.close()
        if queue_client_instance._redis_async is not None:
            await queue_client_instance._redis_async.aclose()


app = FastAPI(title="Booking Middleware Platform", lifespan=lifespan)
app.state.engines = ENGINES
app.state.session_local = SessionLocal
app.state.started_at = time.time()
app.state.bg_tasks = {}

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(MetricsMiddleware)


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    return Response(generate_latest(metrics.REGISTRY), headers={"Content-Type": CONTENT_TYPE_LATEST})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "error_type": type(exc).__name__,
            "message": str(exc),
        },
    )


# Mount /api/v1 routers
app.include_router(public_router)
app.include_router(admin_auth_router)
app.include_router(admin_stream_router)
app.include_router(admin_router)


# ──────────────────────────────────────────
# Legacy Booking & Queue Endpoints (preserved)
# ──────────────────────────────────────────


@app.post("/bookings")
async def reserve(booking: BookingRequest, request: Request, db: Session = Depends(get_db)):
    user_id = request.headers.get("X-User-Id", "anonymous")

    # 1. Domain check first — before burning rate limit slots
    if booking.domain not in ENGINES:
        raise HTTPException(status_code=400, detail="Unknown domain")

    # 2. Fraud pre-filter (sync, fast — no network calls)
    from src.fraud_scoring.pre_filter import evaluate_pre_filter
    booking.extra_data = dict(booking.extra_data or {})
    if booking.quantity != 1:
        booking.extra_data['quantity'] = booking.quantity
    pre_filter_result = evaluate_pre_filter(user_id, booking.extra_data)

    if pre_filter_result == "block":
        fs = FraudScore(booking_id=None, pre_filter_result="block")
        db.add(fs)
        db.commit()
        raise HTTPException(status_code=403, detail="Fraud filter block")

    # 3. Rate limiting (sync Redis call — run in thread to avoid blocking event loop)
    try:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None, lambda: rate_limiter(request, db, domain=booking.domain)
        )
    except HTTPException as e:
        if e.status_code == 429:
            payload = booking.model_dump()
            payload["user_id"] = user_id
            payload["pre_filter_result"] = pre_filter_result
            msg_id = await queue_client_instance.async_enqueue(booking.domain, payload)
            return JSONResponse(status_code=202, content={"status": "queued", "message_id": msg_id})
        raise

    # 4. Reserve booking
    domain_engine = ENGINES[booking.domain]
    domain_lock = get_domain_lock(booking.domain) if is_sqlite(db.get_bind()) else nullcontext()
    try:
        with domain_lock:
            new_booking = domain_engine.reserve(
                db,
                booking.resource_id or "",
                user_id,
                booking.extra_data,
                quantity=booking.quantity or 1,
            )

            if pre_filter_result != "flag":
                fs = FraudScore(booking_id=new_booking.id, pre_filter_result="pass")
                db.add(fs)

            db.commit()

        if pre_filter_result == "flag":
            fpayload = booking.model_dump()
            fpayload["user_id"] = user_id
            fpayload["booking_id"] = str(new_booking.id)
            try:
                await queue_client_instance.async_enqueue("fraud_scoring", fpayload)
            except Exception:
                db.add(FraudScore(booking_id=new_booking.id, pre_filter_result="flag"))
                db.commit()

        return BookingResponse(
            booking_id=new_booking.id,
            status=new_booking.status,
            hold_expires_at=new_booking.hold_expires_at,
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/queue/{message_id}")
def get_queue_status(message_id: str):
    status = queue_client_instance.get_status(message_id)
    if not status:
        raise HTTPException(status_code=404, detail="Message not found")
    return status


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: uuid.UUID, db: Session = Depends(get_db)):
    """Get current status of a booking (for frontend polling)."""
    booking = db.query(Booking).filter(Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    return BookingResponse(
        booking_id=booking.id,
        status=booking.status,
        hold_expires_at=booking.hold_expires_at,
    )


@app.post("/bookings/{booking_id}/commit", response_model=BookingResponse)
def commit(booking_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    domain_engine = ENGINES.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    try:
        confirmed = domain_engine.commit(db, booking_id, booking=booking)
        db.commit()
        return BookingResponse(
            booking_id=confirmed.id,
            status=confirmed.status,
            hold_expires_at=confirmed.hold_expires_at,
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/bookings/{booking_id}/cancel", response_model=BookingResponse)
def cancel(booking_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    domain_engine = ENGINES.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    try:
        cancelled = domain_engine.cancel(db, booking_id, booking=booking)
        db.commit()
        return BookingResponse(
            booking_id=cancelled.id,
            status=cancelled.status,
            hold_expires_at=cancelled.hold_expires_at,
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


# ──────────────────────────────────────────
# Legacy Admin / Monitoring Endpoints (preserved)
# ──────────────────────────────────────────


@app.get("/admin/stats", dependencies=[Depends(require_admin)])
def admin_stats(db: Session = Depends(get_db)):
    """Aggregated booking stats per domain + system-wide counts."""
    now = datetime.now(timezone.utc)

    domains = list(ENGINES.keys())
    per_domain = {}
    for d in domains:
        total = db.query(func.count(Booking.id)).filter(Booking.domain == d).scalar() or 0
        pending = (
            db.query(func.count(Booking.id))
            .filter(
                Booking.domain == d,
                Booking.status == "pending",
                Booking.hold_expires_at > now,
            )
            .scalar()
            or 0
        )
        confirmed = (
            db.query(func.count(Booking.id))
            .filter(Booking.domain == d, Booking.status == "confirmed")
            .scalar()
            or 0
        )
        cancelled = (
            db.query(func.count(Booking.id))
            .filter(Booking.domain == d, Booking.status == "cancelled")
            .scalar()
            or 0
        )
        expired = (
            db.query(func.count(Booking.id))
            .filter(Booking.domain == d, Booking.status == "expired")
            .scalar()
            or 0
        )
        per_domain[d] = {
            "total": total,
            "pending": pending,
            "confirmed": confirmed,
            "cancelled": cancelled,
            "expired": expired,
        }

    total_all = sum(v["total"] for v in per_domain.values())
    return {"domains": per_domain, "total_bookings": total_all}


@app.get("/admin/rate-limits", dependencies=[Depends(require_admin)])
def admin_rate_limits():
    """Read current rate limit counters and adaptive limits from Redis."""
    r = _get_redis()
    counters = {k: r.get(k) for k in r.keys("rl:*")}
    return {"rate_limits": counters}


@app.get("/admin/fraud-scores", dependencies=[Depends(require_admin)])
def admin_fraud_scores(db: Session = Depends(get_db)):
    rows = db.query(FraudScore).order_by(FraudScore.created_at.desc()).limit(100).all()
    return [
        {
            "id": str(r.id),
            "booking_id": str(r.booking_id) if r.booking_id else None,
            "pre_filter_result": r.pre_filter_result,
            "llm_score": r.llm_score,
            "llm_reasoning": r.llm_reasoning,
            "scored_at": r.scored_at.isoformat() if r.scored_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@app.get("/admin/anomaly-alerts", dependencies=[Depends(require_admin)])
def admin_anomaly_alerts(db: Session = Depends(get_db)):
    rows = db.query(AnomalyAlert).order_by(AnomalyAlert.detected_at.desc()).limit(100).all()
    return [
        {
            "id": str(r.id),
            "detected_at": r.detected_at.isoformat() if r.detected_at else None,
            "scope": r.scope,
            "anomaly_type": r.anomaly_type,
            "severity": r.severity,
            "details": r.details,
        }
        for r in rows
    ]


@app.get("/admin/queue-status", dependencies=[Depends(require_admin)])
async def admin_queue_status():
    """Return per-domain queue depths."""
    domains = list(ENGINES.keys()) + ["fraud_scoring"]
    depths = {}
    for d in domains:
        try:
            depths[d] = int(await asyncio.wait_for(queue_client_instance._async_get_depth(d), timeout=1.5))
        except Exception:
            depths[d] = 0
    return {"queues": depths, "total_depth": sum(depths.values())}


@app.get("/admin/bookings", dependencies=[Depends(require_admin)])
def admin_bookings(db: Session = Depends(get_db)):
    rows = db.query(Booking).order_by(Booking.created_at.desc()).limit(200).all()
    return [
        {
            "id": str(r.id),
            "domain": r.domain,
            "resource_id": r.resource_id,
            "user_id": r.user_id,
            "status": r.status,
            "hold_expires_at": r.hold_expires_at.isoformat() if r.hold_expires_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


# ──────────────────────────────────────────
# Serve Built Customer & Admin SPAs + Legacy /apps
# ──────────────────────────────────────────

apps_dir = Path(__file__).resolve().parent.parent.parent / "apps"
admin_dist_dir = apps_dir / "admin" / "dist"
customer_dist_dir = apps_dir / "customer" / "dist"

_ADMIN_SPA_ROUTES = [
    "/admin",
    "/admin/",
    "/admin/login",
    "/admin/overview",
    "/admin/bookings-ops",
    "/admin/domains",
    "/admin/configs",
    "/admin/seats",
    "/admin/capacity",
    "/admin/slots",
    "/admin/resources",
    "/admin/queues",
    "/admin/rate-limiter",
    "/admin/analytics",
    "/admin/fraud",
    "/admin/health",
    "/admin/users",
    "/admin/audit-logs",
    "/admin/settings",
]

if admin_dist_dir.is_dir():
    admin_assets_dir = admin_dist_dir / "assets"
    if admin_assets_dir.is_dir():
        app.mount("/admin/assets", StaticFiles(directory=str(admin_assets_dir)), name="admin-assets")

    def _serve_admin_spa():
        return FileResponse(str(admin_dist_dir / "index.html"))

    for _route in _ADMIN_SPA_ROUTES:
        app.add_api_route(_route, _serve_admin_spa, methods=["GET"], include_in_schema=False)

if customer_dist_dir.is_dir():
    customer_assets_dir = customer_dist_dir / "assets"
    if customer_assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(customer_assets_dir)), name="customer-assets")

    def _serve_customer_spa():
        return FileResponse(str(customer_dist_dir / "index.html"))

    for _route in ["/", "/explore", "/my-bookings", "/profile", "/login", "/register"]:
        app.add_api_route(_route, _serve_customer_spa, methods=["GET"], include_in_schema=False)

    @app.get("/book/{rest_of_path:path}", include_in_schema=False)
    def serve_customer_booking_spa(rest_of_path: str):
        return FileResponse(str(customer_dist_dir / "index.html"))
_LEGACY_APP_REDIRECTS = {
    "/apps": "/",
    "/apps/": "/",
    "/apps/index.html": "/",
    "/apps/admin-dashboard": "/admin/",
    "/apps/admin-dashboard/": "/admin/",
    "/apps/admin-dashboard/index.html": "/admin/",
    "/apps/seat-booking-vendor": "/book/seat_booking",
    "/apps/seat-booking-vendor/": "/book/seat_booking",
    "/apps/seat-booking-vendor/index.html": "/book/seat_booking",
    "/apps/capacity-booking-vendor": "/book/capacity_booking",
    "/apps/capacity-booking-vendor/": "/book/capacity_booking",
    "/apps/capacity-booking-vendor/index.html": "/book/capacity_booking",
}

for _legacy_path, _target_url in _LEGACY_APP_REDIRECTS.items():
    def _make_redirect(dest: str):
        def _redirect():
            return RedirectResponse(url=dest, status_code=307)
        return _redirect

    app.add_api_route(_legacy_path, _make_redirect(_target_url), methods=["GET"], include_in_schema=False)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)
