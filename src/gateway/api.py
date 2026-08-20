import uuid
import time
import asyncio
from typing import List, Dict, Any
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker, Session

from src.data.models import Base, Booking, RateLimitState, FraudScore, AnomalyAlert
from src.engine.config_loader import load_domain_config
from src.engine.booking_engine import BookingEngine
from src.gateway.request_schema import BookingRequest, BookingResponse
from src.gateway.middleware import rate_limiter
from src.concurrency_controller.signal_collector import accumulator
from src.concurrency_controller.controller import run_controller_loop
from src.data.queue_client import queue_client_instance
from src.workers.booking_worker import run_queue_worker

# DB Setup
engine = create_engine("sqlite:///booking.db", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        try:
            response = await call_next(request)
            is_error = response.status_code >= 500
        except Exception:
            is_error = True
            raise
        finally:
            latency_ms = (time.time() - start_time) * 1000.0
            accumulator.record_request(latency_ms, is_error)
        return response

@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)

    controller_task = asyncio.create_task(run_controller_loop(SessionLocal))

    WORKER_COUNT = 2
    worker_tasks = [asyncio.create_task(run_queue_worker(SessionLocal, ENGINES, i)) for i in range(WORKER_COUNT)]
        
    from src.workers.fraud_worker import run_fraud_worker
    fraud_worker_task = asyncio.create_task(run_fraud_worker(SessionLocal, ENGINES))
        
    from src.anomaly.detector import run_anomaly_detector
    anomaly_task = asyncio.create_task(run_anomaly_detector(SessionLocal))
        
    yield
    controller_task.cancel()
    fraud_worker_task.cancel()
    anomaly_task.cancel()
    for task in worker_tasks:
        task.cancel()

app = FastAPI(title="Booking Middleware Platform", lifespan=lifespan)
app.add_middleware(MetricsMiddleware)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Load engines
ENGINES = {}
config_dir = Path("config/domains")
for filepath in config_dir.glob("*.yaml"):
    config = load_domain_config(filepath)
    ENGINES[config.domain_name] = BookingEngine(config)

@app.post("/bookings")
async def reserve(booking: BookingRequest, request: Request, db: Session = Depends(get_db)):
    user_id = request.headers.get('X-User-Id', 'anonymous')

    # 1. Domain check first — before burning rate limit slots
    if booking.domain not in ENGINES:
        raise HTTPException(status_code=400, detail="Unknown domain")

    # 2. Fraud pre-filter (sync, fast — no network calls)
    from src.fraud_scoring.pre_filter import evaluate_pre_filter
    from src.data.models import FraudScore
    pre_filter_result = evaluate_pre_filter(user_id, booking.extra_data)

    if pre_filter_result == 'block':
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
            payload['user_id'] = user_id
            payload['pre_filter_result'] = pre_filter_result
            msg_id = await queue_client_instance.async_enqueue(booking.domain, payload)
            return JSONResponse(status_code=202, content={"status": "queued", "message_id": msg_id})
        raise

    # 4. Reserve booking
    domain_engine = ENGINES[booking.domain]
    try:
        new_booking = domain_engine.reserve(db, booking.resource_id, user_id, booking.extra_data)

        if pre_filter_result == 'flag':
            fpayload = booking.model_dump()
            fpayload['user_id'] = user_id
            fpayload['booking_id'] = str(new_booking.id)
            await queue_client_instance.async_enqueue('fraud_scoring', fpayload)
        else:
            fs = FraudScore(booking_id=new_booking.id, pre_filter_result="pass")
            db.add(fs)

        db.commit()
        return BookingResponse(
            booking_id=new_booking.id,
            status=new_booking.status,
            hold_expires_at=new_booking.hold_expires_at
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

# ──────────────────────────────────────────
# Admin / Monitoring Endpoints
# ──────────────────────────────────────────

@app.get("/admin/stats")
def admin_stats(db: Session = Depends(get_db)):
    """Aggregated booking stats per domain + system-wide counts."""
    now = datetime.now(timezone.utc)

    # Per-domain breakdown
    domains = list(ENGINES.keys())
    per_domain = {}
    for d in domains:
        total = db.query(func.count(Booking.id)).filter(Booking.domain == d).scalar() or 0
        pending = db.query(func.count(Booking.id)).filter(
            Booking.domain == d, Booking.status == 'pending',
            Booking.hold_expires_at > now
        ).scalar() or 0
        confirmed = db.query(func.count(Booking.id)).filter(
            Booking.domain == d, Booking.status == 'confirmed'
        ).scalar() or 0
        cancelled = db.query(func.count(Booking.id)).filter(
            Booking.domain == d, Booking.status == 'cancelled'
        ).scalar() or 0
        expired = db.query(func.count(Booking.id)).filter(
            Booking.domain == d, Booking.status == 'expired'
        ).scalar() or 0
        per_domain[d] = {
            "total": total, "pending": pending,
            "confirmed": confirmed, "cancelled": cancelled, "expired": expired
        }

    # Global totals
    total_all = sum(v["total"] for v in per_domain.values())
    return {"domains": per_domain, "total_bookings": total_all}


@app.get("/admin/rate-limits")
def admin_rate_limits():
    """Read current rate limit counters and adaptive limits from Redis."""
    import redis as syncredis
    import os
    r = syncredis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)

    counters = {k: r.get(k) for k in r.keys("rl:*")}
    return {"rate_limits": counters}


@app.get("/admin/fraud-scores")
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


@app.get("/admin/anomaly-alerts")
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


@app.get("/admin/queue-status")
def admin_queue_status():
    """Return per-domain queue depths."""
    domains = list(ENGINES.keys()) + ["fraud_scoring"]
    depths = {}
    for d in domains:
        depths[d] = queue_client_instance.get_depth(d)
    return {"queues": depths, "total_depth": queue_client_instance.get_total_depth()}


@app.get("/admin/bookings")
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
# Serve static apps
# ──────────────────────────────────────────
apps_dir = Path(__file__).resolve().parent.parent.parent / "apps"
if apps_dir.is_dir():
    from fastapi.responses import RedirectResponse
    from starlette.staticfiles import StaticFiles as SM

    app.mount("/apps", StaticFiles(directory=str(apps_dir), html=True), name="apps")

    @app.get("/")
    def root_redirect():
        return RedirectResponse(url="/apps/index.html")

@app.get("/queue/{message_id}")
def get_queue_status(message_id: str):
    status = queue_client_instance.get_status(message_id)
    if not status:
        raise HTTPException(status_code=404, detail="Message not found")
    return status

@app.get("/bookings/{booking_id}")
def get_booking(booking_id: uuid.UUID, db: Session = Depends(get_db)):
    """Get current status of a booking (for frontend polling)."""
    from src.data.models import ensure_tzaware
    booking = db.query(Booking).filter(Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    
    now = datetime.now(timezone.utc)
    expires = ensure_tzaware(booking.hold_expires_at)
    
    # Auto-expire if hold has passed
    if booking.status == 'pending' and expires and expires <= now:
        booking.status = 'expired'
        db.commit()
    
    return BookingResponse(
        booking_id=booking.id,
        status=booking.status,
        hold_expires_at=booking.hold_expires_at
    )

@app.post("/bookings/{booking_id}/commit", response_model=BookingResponse)
def commit(booking_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    from src.engine import state_store
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    domain_engine = ENGINES.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    try:
        # Pass the already-fetched booking to avoid double-fetch
        confirmed = domain_engine.commit(db, booking_id, booking=booking)
        db.commit()
        return BookingResponse(
            booking_id=confirmed.id,
            status=confirmed.status,
            hold_expires_at=confirmed.hold_expires_at
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/bookings/{booking_id}/cancel", response_model=BookingResponse)
def cancel(booking_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    
    from src.engine import state_store
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")
        
    domain_engine = ENGINES.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")
        
    try:
        # Pass the already-fetched booking to avoid double-fetch
        cancelled = domain_engine.cancel(db, booking_id, booking=booking)
        db.commit()
        return BookingResponse(
            booking_id=cancelled.id,
            status=cancelled.status,
            hold_expires_at=cancelled.hold_expires_at
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
