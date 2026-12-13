"""
Versioned REST & SSE API routers (/api/v1/...) for Customer & Admin applications.
"""

import asyncio
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import time
import uuid
from typing import Any, Dict, List, Optional

import yaml
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from src.concurrency_controller.signal_collector import accumulator
from src.data.database import is_sqlite
from src.data.models import (
    AnomalyAlert,
    AuditLog,
    Booking,
    FraudScore,
    Payment,
    User,
    ensure_tzaware,
)
from src.data.queue_client import queue_client_instance
from src.engine import state_store
from src.engine.booking_engine import BookingEngine
from src.engine.config_loader import load_domain_config
from src.engine.domain_adapter import DomainConfig
from src.fraud_scoring import pre_filter as fraud_pre_filter
from src.gateway.auth import (
    consume_sse_ticket,
    create_access_token,
    create_refresh_token,
    create_sse_ticket,
    get_current_user,
    get_db,
    get_domain_lock,
    get_optional_user,
    hash_password,
    require_admin,
    rotate_refresh_token,
    verify_password,
)
from src.gateway.middleware import (
    _get_redis,
    enforce_auth_rate_limit,
    get_rate_limit_config,
    rate_limiter,
    update_rate_limit_config,
)
from src.gateway.request_schema import (
    AdminBookingActionRequest,
    AdminUserUpdate,
    BlacklistUpdateRequest,
    BookingRequest,
    CapacityUpdateRequest,
    DomainConfigCreate,
    DomainConfigUpdate,
    InventoryUpdateRequest,
    LoginRequest,
    PaymentIntentRequest,
    PaymentRequest,
    PaymentWebhookRequest,
    PlatformSettingsUpdate,
    RateLimitConfigUpdate,
    RefreshTokenRequest,
    RegisterRequest,
    RescheduleRequest,
    ResourcesUpdateRequest,
    SeatLayoutUpdateRequest,
    SlotConfigUpdateRequest,
    StreamTicketResponse,
    TokenResponse,
    UserProfileUpdate,
    UserResponse,
)

DOMAINS_DIR = Path("config/domains")
FRAUD_RULES_PATH = Path("config/fraud_rules.yaml")
ANOMALY_RULES_PATH = Path("config/anomaly_rules.yaml")
_DEV_DEFAULT_WEBHOOK_SECRET = "dev-insecure-webhook-secret-change-in-prod"


def _get_webhook_secret() -> str:
    return os.getenv("PAYMENT_WEBHOOK_SECRET", _DEV_DEFAULT_WEBHOOK_SECRET)


def _compute_canonical_webhook_hmac(
    booking_id: uuid.UUID,
    provider_ref: str,
    amount: float,
    currency: str = "USD",
) -> str:
    secret = _get_webhook_secret().encode("utf-8")
    msg = f"{booking_id}:{provider_ref}:{float(amount):.2f}:{currency}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()

public_router = APIRouter(prefix="/api/v1", tags=["v1-public"])
admin_router = APIRouter(
    prefix="/api/v1/admin",
    tags=["v1-admin"],
    dependencies=[Depends(require_admin)],
)
admin_auth_router = APIRouter(prefix="/api/v1/admin/auth", tags=["v1-admin-auth"])
admin_stream_router = APIRouter(prefix="/api/v1/admin", tags=["v1-admin-stream"])


# ──────────────────────────────────────────────────────────────────────
# Shared Helpers
# ──────────────────────────────────────────────────────────────────────


def _get_engines(request: Request) -> Dict[str, BookingEngine]:
    return getattr(request.app.state, "engines", {})


def _get_engine_or_404(engines: Dict[str, BookingEngine], domain_name: str) -> BookingEngine:
    engine = engines.get(domain_name)
    if not engine:
        raise HTTPException(status_code=404, detail=f"Domain '{domain_name}' not found")
    return engine


def _serialize_user(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        is_active=user.is_active,
        created_at=ensure_tzaware(user.created_at),
    )


def _compute_booking_amount(
    config: DomainConfig,
    resource_id: str,
    quantity: int = 1,
    extra_data: Optional[Dict[str, Any]] = None,
) -> float:
    extra = extra_data or {}
    pricing = config.pricing or {}
    base_price = float(pricing.get("base_price", 0.0))
    booking_type = config.booking_type

    if booking_type == "seat_based" and config.seat_layout:
        row = resource_id.split("-", 1)[0] if "-" in resource_id else ""
        for sec in config.seat_layout.get("sections", []):
            if row in sec.get("rows", []):
                return round(float(sec.get("price", base_price)) * quantity, 2)
        return round(base_price * quantity, 2)

    if booking_type == "capacity_based" and config.resources:
        for res in config.resources:
            if res.get("id") == resource_id:
                return round(float(res.get("price", base_price)) * quantity, 2)

    if booking_type == "inventory_based" and config.inventory_items:
        for item in config.inventory_items:
            if item.get("id") == resource_id:
                return round(float(item.get("price", base_price)) * quantity, 2)

    if booking_type == "resource_based" and config.resources:
        unit_price = base_price
        for res in config.resources:
            if res.get("id") == resource_id:
                unit_price = float(res.get("price_per_night", res.get("price", base_price)))
                break
        nights = 1
        start_date = extra.get("start_date")
        end_date = extra.get("end_date")
        if start_date and end_date:
            try:
                s_dt = state_store._parse_iso_dt(str(start_date))
                e_dt = state_store._parse_iso_dt(str(end_date))
                nights = max(1, (e_dt - s_dt).days)
            except Exception:
                nights = 1
        return round(unit_price * nights * quantity, 2)

    return round(base_price * quantity, 2)


def _serialize_payment(payment: Optional[Payment]) -> Optional[Dict[str, Any]]:
    if not payment:
        return None
    return {
        "id": str(payment.id),
        "booking_id": str(payment.booking_id),
        "user_id": payment.user_id,
        "amount": payment.amount,
        "currency": payment.currency,
        "status": payment.status,
        "provider_ref": payment.provider_ref,
        "created_at": ensure_tzaware(payment.created_at).isoformat() if payment.created_at else None,
    }


def _serialize_booking(
    booking: Booking,
    config: Optional[DomainConfig] = None,
    payment: Optional[Payment] = None,
) -> Dict[str, Any]:
    qty = booking.quantity if booking.quantity is not None else 1
    hold_exp = ensure_tzaware(booking.hold_expires_at)
    effective_status = booking.status
    if effective_status == "pending" and hold_exp and hold_exp <= datetime.now(timezone.utc):
        effective_status = "expired"

    currency = (config.pricing or {}).get("currency", "USD") if config else "USD"
    amount = (
        _compute_booking_amount(config, booking.resource_id, qty, booking.extra_data)
        if config
        else 0.0
    )

    return {
        "id": str(booking.id),
        "booking_id": str(booking.id),
        "domain": booking.domain,
        "resource_id": booking.resource_id,
        "user_id": booking.user_id,
        "status": effective_status,
        "quantity": qty,
        "hold_expires_at": hold_exp.isoformat() if hold_exp else None,
        "created_at": ensure_tzaware(booking.created_at).isoformat() if booking.created_at else None,
        "updated_at": ensure_tzaware(booking.updated_at).isoformat() if booking.updated_at else None,
        "extra_data": booking.extra_data or {},
        "idempotency_key": booking.idempotency_key,
        "booking_type": config.booking_type if config else None,
        "display_name": config.display_name or config.domain_name if config else booking.domain,
        "cancellation_rule": config.cancellation_rule if config else None,
        "payment_required": bool(config.payment_required) if config else False,
        "amount": amount,
        "currency": currency,
        "payment": _serialize_payment(payment),
    }


def _record_audit(
    db: Session,
    actor_id: str,
    actor_role: str,
    action: str,
    target_type: str,
    target_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    db.add(
        AuditLog(
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details or {},
        )
    )


def _save_and_reload_domain(
    engines: Dict[str, BookingEngine],
    domain_name: str,
    config_data: Dict[str, Any],
) -> DomainConfig:
    DOMAINS_DIR.mkdir(parents=True, exist_ok=True)
    filepath = DOMAINS_DIR / f"{domain_name}.yaml"
    validated = DomainConfig(**config_data)
    with open(filepath, "w") as f:
        yaml.safe_dump(validated.model_dump(exclude_none=True), f, sort_keys=False)
    reloaded = load_domain_config(filepath)
    from src.gateway.metrics import domain_types
    domain_types[domain_name] = reloaded.booking_type
    engines[domain_name] = BookingEngine(reloaded)
    return reloaded


def _resolve_actor_id(current_user: Optional[User], request: Request) -> str:
    if current_user is not None:
        return str(current_user.id)
    return request.headers.get("X-User-Id", "anonymous")


def _assert_booking_access(booking: Booking, current_user: Optional[User]) -> None:
    if current_user is None:
        return
    if current_user.role == "admin":
        return
    if booking.user_id not in (str(current_user.id), current_user.email):
        raise HTTPException(status_code=403, detail="You do not have permission to modify this booking")


# ──────────────────────────────────────────────────────────────────────
# Public Auth & User Endpoints
# ──────────────────────────────────────────────────────────────────────


@public_router.post("/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register_customer(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, "register")
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    user = User(
        email=payload.email,
        name=payload.name.strip(),
        password_hash=hash_password(payload.password),
        role="customer",
        is_active=True,
    )
    db.add(user)
    db.flush()
    _record_audit(db, str(user.id), "customer", "user_register", "user", str(user.id), {"email": user.email})
    db.commit()
    db.refresh(user)

    token = create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})
    refresh = create_refresh_token(str(user.id), user.role)
    return TokenResponse(access_token=token, refresh_token=refresh, user=_serialize_user(user))


@public_router.post("/auth/login", response_model=TokenResponse)
def login_user(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, "login")
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled")

    token = create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})
    refresh = create_refresh_token(str(user.id), user.role)
    return TokenResponse(access_token=token, refresh_token=refresh, user=_serialize_user(user))


@public_router.post("/auth/refresh", response_model=TokenResponse)
def refresh_user_token(payload: RefreshTokenRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, "refresh")
    user, new_access, new_refresh = rotate_refresh_token(payload.refresh_token, db)
    return TokenResponse(access_token=new_access, refresh_token=new_refresh, user=_serialize_user(user))


@public_router.get("/auth/me", response_model=UserResponse)
def auth_me(current_user: User = Depends(get_current_user)):
    return _serialize_user(current_user)


@public_router.get("/users/profile", response_model=UserResponse)
def get_user_profile(current_user: User = Depends(get_current_user)):
    return _serialize_user(current_user)


@public_router.patch("/users/profile", response_model=UserResponse)
def update_user_profile(
    payload: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.name is not None:
        current_user.name = payload.name.strip()
    if payload.password is not None:
        current_user.password_hash = hash_password(payload.password)
    _record_audit(db, str(current_user.id), current_user.role, "profile_update", "user", str(current_user.id))
    db.commit()
    db.refresh(current_user)
    return _serialize_user(current_user)


@public_router.get("/users/bookings")
def get_user_bookings(
    request: Request,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    # Expire stale holds first so statuses are up to date
    state_store.expire_stale_holds(db)
    db.commit()

    identifiers = [str(current_user.id), current_user.email]
    query = db.query(Booking).filter(Booking.user_id.in_(identifiers))
    if status_filter:
        query = query.filter(Booking.status == status_filter)
    rows = query.order_by(Booking.created_at.desc()).limit(200).all()

    booking_ids = [b.id for b in rows]
    payments_by_bid: Dict[uuid.UUID, Payment] = {}
    if booking_ids:
        payments = (
            db.query(Payment)
            .filter(Payment.booking_id.in_(booking_ids))
            .order_by(Payment.created_at.desc())
            .all()
        )
        for p in payments:
            if p.booking_id not in payments_by_bid:
                payments_by_bid[p.booking_id] = p

    items = [
        _serialize_booking(
            b,
            config=engines[b.domain].config if b.domain in engines else None,
            payment=payments_by_bid.get(b.id),
        )
        for b in rows
    ]
    return {"bookings": items, "total": len(items)}


# ──────────────────────────────────────────────────────────────────────
# Public Domain & Availability Discovery
# ──────────────────────────────────────────────────────────────────────


@public_router.get("/domains")
def list_domains(request: Request, db: Session = Depends(get_db)):
    engines = _get_engines(request)
    domains_out: List[Dict[str, Any]] = []
    for name, eng in sorted(engines.items()):
        cfg = eng.config.model_dump()
        try:
            avail = eng.get_availability(db)
            cfg["availability_summary"] = avail.get("summary", {})
        except Exception:
            cfg["availability_summary"] = {}
        domains_out.append(cfg)
    return {"domains": domains_out, "total": len(domains_out)}


@public_router.get("/domains/{domain_name}")
def get_domain_detail(domain_name: str, request: Request, db: Session = Depends(get_db)):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    cfg = eng.config.model_dump()
    try:
        avail = eng.get_availability(db)
        cfg["availability_summary"] = avail.get("summary", {})
    except Exception:
        cfg["availability_summary"] = {}
    return cfg


@public_router.get("/availability/{domain_name}")
def get_domain_availability(
    domain_name: str,
    request: Request,
    date: Optional[str] = None,
    provider: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    type: Optional[str] = None,
    guests: Optional[int] = None,
    row: Optional[str] = None,
    section: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    resource_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    filters = {
        k: v
        for k, v in {
            "date": date,
            "provider": provider,
            "start_date": start_date,
            "end_date": end_date,
            "type": type,
            "guests": guests,
            "row": row,
            "section": section,
            "status": status_filter,
            "resource_id": resource_id,
        }.items()
        if v is not None
    }
    try:
        return eng.get_availability(db, **filters)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ──────────────────────────────────────────────────────────────────────
# Public Bookings Lifecycle (v1)
# ──────────────────────────────────────────────────────────────────────


@public_router.post("/bookings")
async def create_booking_v1(
    booking: BookingRequest,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    user_id = _resolve_actor_id(current_user, request)

    if booking.domain not in engines:
        raise HTTPException(status_code=400, detail="Unknown domain")

    if not booking.resource_id and not booking.resource_ids:
        raise HTTPException(status_code=400, detail="Either resource_id or resource_ids is required")

    extra_data = dict(booking.extra_data or {})
    if booking.start_date:
        extra_data["start_date"] = booking.start_date
    if booking.end_date:
        extra_data["end_date"] = booking.end_date
    if booking.provider:
        extra_data["provider"] = booking.provider

    # Idempotency check before rate limiter for single reservations
    if idempotency_key and booking.resource_id and not booking.resource_ids:
        existing = state_store.get_by_idempotency_key(db, booking.domain, idempotency_key)
        if existing and existing.status in ("pending", "confirmed"):
            return _serialize_booking(existing, config=engines[booking.domain].config)

    # Fraud pre-filter
    extra_data["quantity"] = len(booking.resource_ids) if booking.resource_ids else (booking.quantity if booking.quantity != 1 else extra_data.get("quantity", 1))
    pre_filter_result = fraud_pre_filter.evaluate_pre_filter(user_id, extra_data)
    if pre_filter_result == "block":
        db.add(FraudScore(booking_id=None, pre_filter_result="block"))
        db.commit()
        raise HTTPException(status_code=403, detail="Fraud filter block")

    # Rate limiting (429 -> enqueue in RabbitMQ and return 202)
    try:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: rate_limiter(
                request,
                db,
                domain=booking.domain,
                user_id_override=user_id,
            ),
        )
    except HTTPException as e:
        if e.status_code == 429:
            payload = booking.model_dump()
            payload["extra_data"] = extra_data
            payload["idempotency_key"] = idempotency_key
            payload["user_id"] = user_id
            payload["pre_filter_result"] = pre_filter_result
            if not payload.get("resource_id") and booking.resource_ids:
                payload["resource_id"] = booking.resource_ids[0]
            msg_id = await queue_client_instance.async_enqueue(booking.domain, payload)
            return JSONResponse(status_code=202, content={"status": "queued", "message_id": msg_id})
        raise

    async def _enqueue_fraud_flag(fpayload: Dict[str, Any], b_id: uuid.UUID) -> None:
        try:
            await queue_client_instance.async_enqueue("fraud_scoring", fpayload)
        except Exception:
            try:
                db.add(FraudScore(booking_id=b_id, pre_filter_result="flag"))
                db.commit()
            except Exception:
                db.rollback()

    domain_engine = engines[booking.domain]
    domain_lock = get_domain_lock(booking.domain) if is_sqlite(db.get_bind()) else nullcontext()
    try:
        if booking.resource_ids:
            with domain_lock:
                created_list = domain_engine.reserve_batch(
                    db,
                    booking.resource_ids,
                    user_id,
                    extra_data=extra_data,
                    idempotency_key=idempotency_key,
                )
                if pre_filter_result != "flag":
                    for b in created_list:
                        db.add(FraudScore(booking_id=b.id, pre_filter_result="pass"))
                db.commit()

            if pre_filter_result == "flag":
                for b in created_list:
                    fpayload = dict(booking.model_dump(), extra_data=extra_data)
                    fpayload["resource_id"] = b.resource_id
                    fpayload["user_id"] = user_id
                    fpayload["booking_id"] = str(b.id)
                    await _enqueue_fraud_flag(fpayload, b.id)

            serialized = [_serialize_booking(b, config=domain_engine.config) for b in created_list]
            primary = dict(serialized[0])
            primary["bookings"] = serialized
            primary["total_amount"] = round(sum(item["amount"] for item in serialized), 2)
            return primary

        with domain_lock:
            new_booking = domain_engine.reserve(
                db,
                booking.resource_id or "",
                user_id,
                extra_data=extra_data,
                quantity=booking.quantity or 1,
                idempotency_key=idempotency_key,
            )
            if pre_filter_result != "flag":
                db.add(FraudScore(booking_id=new_booking.id, pre_filter_result="pass"))
            db.commit()

        if pre_filter_result == "flag":
            fpayload = dict(booking.model_dump(), extra_data=extra_data)
            fpayload["user_id"] = user_id
            fpayload["booking_id"] = str(new_booking.id)
            await _enqueue_fraud_flag(fpayload, new_booking.id)

        return _serialize_booking(new_booking, config=domain_engine.config)

    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@public_router.post("/bookings/{booking_id}/payment-intent")
def create_payment_intent_v1(
    booking_id: uuid.UUID,
    request: Request,
    payload: Optional[PaymentIntentRequest] = None,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    _assert_booking_access(booking, current_user)
    domain_engine = engines.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    if booking.status == "pending":
        hold_exp = ensure_tzaware(booking.hold_expires_at)
        if hold_exp and hold_exp <= datetime.now(timezone.utc):
            booking.status = "expired"
            db.commit()
            raise HTTPException(status_code=400, detail="Hold has expired")
    elif booking.status == "confirmed":
        db.rollback()
        raise HTTPException(status_code=400, detail="Booking is already confirmed")
    else:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Cannot create payment intent for booking in status {booking.status}")

    req = payload or PaymentIntentRequest()
    qty = booking.quantity if booking.quantity is not None else 1
    computed_amount = _compute_booking_amount(
        domain_engine.config, booking.resource_id, qty, booking.extra_data
    )
    final_amount = float(req.amount) if req.amount is not None else computed_amount

    existing = (
        db.query(Payment)
        .filter(Payment.booking_id == booking.id, Payment.status == "pending")
        .order_by(Payment.created_at.desc())
        .first()
    )
    if existing:
        payment = existing
        payment.amount = final_amount
        payment.currency = req.currency
    else:
        payment = Payment(
            booking_id=booking.id,
            user_id=booking.user_id,
            amount=final_amount,
            currency=req.currency,
            status="pending",
            provider_ref=f"pi_{uuid.uuid4().hex[:16]}",
        )
        db.add(payment)

    db.commit()
    db.refresh(payment)
    hmac_sig = _compute_canonical_webhook_hmac(
        booking.id,
        payment.provider_ref or "",
        float(payment.amount),
        payment.currency,
    )
    return {
        "payment_id": str(payment.id),
        "booking_id": str(booking.id),
        "provider_ref": payment.provider_ref,
        "amount": payment.amount,
        "currency": payment.currency,
        "status": payment.status,
        "hmac_signature": hmac_sig,
    }


@public_router.post("/payments/webhook")
async def payment_webhook_v1(request: Request, db: Session = Depends(get_db)):
    raw_body = await request.body()
    sig_header = request.headers.get("X-Webhook-Signature", "").strip()
    if sig_header.startswith("sha256="):
        sig_header = sig_header[len("sha256="):].strip()
    if not sig_header:
        raise HTTPException(status_code=401, detail="Missing X-Webhook-Signature")

    try:
        body_dict = json.loads(raw_body.decode("utf-8"))
        payload = PaymentWebhookRequest(**body_dict)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid webhook payload: {exc}")

    secret = _get_webhook_secret().encode("utf-8")
    expected_raw = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    expected_canonical = (
        _compute_canonical_webhook_hmac(
            payload.booking_id,
            payload.provider_ref,
            float(payload.amount),
            payload.currency,
        )
        if payload.amount is not None
        else None
    )
    if not (
        hmac.compare_digest(sig_header, expected_raw)
        or (expected_canonical is not None and hmac.compare_digest(sig_header, expected_canonical))
    ):
        raise HTTPException(status_code=401, detail="Invalid X-Webhook-Signature")

    engines = _get_engines(request)
    booking = state_store.get_booking_for_update(db, payload.booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    domain_engine = engines.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    payment = (
        db.query(Payment)
        .filter(Payment.booking_id == booking.id, Payment.provider_ref == payload.provider_ref)
        .first()
    )
    if not payment:
        payment = (
            db.query(Payment)
            .filter(Payment.booking_id == booking.id)
            .order_by(Payment.created_at.desc())
            .first()
        )

    try:
        if payload.status == "verified":
            confirmed = domain_engine.commit(db, booking.id, booking=booking)
            qty = confirmed.quantity if confirmed.quantity is not None else 1
            computed_amount = _compute_booking_amount(
                domain_engine.config, confirmed.resource_id, qty, confirmed.extra_data
            )
            final_amount = float(payload.amount) if payload.amount is not None else computed_amount
            if payment is None:
                payment = Payment(
                    booking_id=confirmed.id,
                    user_id=confirmed.user_id,
                    amount=final_amount,
                    currency=payload.currency,
                    status="verified",
                    provider_ref=payload.provider_ref,
                )
                db.add(payment)
            else:
                payment.status = "verified"
                payment.provider_ref = payload.provider_ref
                if payload.amount is not None:
                    payment.amount = float(payload.amount)
        else:
            if payment is None:
                payment = Payment(
                    booking_id=booking.id,
                    user_id=booking.user_id,
                    amount=float(payload.amount or 0.0),
                    currency=payload.currency,
                    status="failed",
                    provider_ref=payload.provider_ref,
                )
                db.add(payment)
            else:
                payment.status = "failed"
            confirmed = booking

        audit_action = (
            "payment.webhook_verified" if payload.status == "verified" else "payment.webhook_failed"
        )
        _record_audit(
            db,
            "payment_webhook",
            "system",
            audit_action,
            "booking",
            str(booking.id),
            {"provider_ref": payload.provider_ref, "status": payload.status, "amount": payment.amount},
        )
        db.commit()
        db.refresh(payment)
        return _serialize_booking(confirmed, config=domain_engine.config, payment=payment)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@public_router.get("/bookings/{booking_id}")
def get_booking_v1(booking_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    engines = _get_engines(request)
    booking = db.query(Booking).filter(Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    payment = (
        db.query(Payment)
        .filter(Payment.booking_id == booking.id)
        .order_by(Payment.created_at.desc())
        .first()
    )
    cfg = engines[booking.domain].config if booking.domain in engines else None
    return _serialize_booking(booking, config=cfg, payment=payment)


@public_router.post("/bookings/{booking_id}/pay")
def pay_booking_v1(
    booking_id: uuid.UUID,
    payload: PaymentRequest,
    request: Request,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    _assert_booking_access(booking, current_user)
    domain_engine = engines.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    try:
        confirmed = domain_engine.commit(db, booking_id, booking=booking)
        qty = confirmed.quantity if confirmed.quantity is not None else 1
        computed_amount = _compute_booking_amount(
            domain_engine.config, confirmed.resource_id, qty, confirmed.extra_data
        )
        final_amount = payload.amount if payload.amount is not None else computed_amount
        provider_ref = payload.provider_ref or f"pay_{uuid.uuid4().hex[:12]}"

        payment = Payment(
            booking_id=confirmed.id,
            user_id=confirmed.user_id,
            amount=float(final_amount),
            currency=payload.currency,
            status="verified",
            provider_ref=provider_ref,
        )
        db.add(payment)
        _record_audit(
            db,
            _resolve_actor_id(current_user, request),
            current_user.role if current_user else "customer",
            "booking_payment_verified",
            "booking",
            str(confirmed.id),
            {"amount": final_amount, "currency": payload.currency, "method": payload.payment_method, "provider_ref": provider_ref},
        )
        db.commit()
        db.refresh(payment)
        return _serialize_booking(confirmed, config=domain_engine.config, payment=payment)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@public_router.post("/bookings/{booking_id}/commit")
def commit_booking_v1(
    booking_id: uuid.UUID,
    request: Request,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    _assert_booking_access(booking, current_user)
    domain_engine = engines.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    try:
        confirmed = domain_engine.commit(db, booking_id, booking=booking)
        db.commit()
        payment = (
            db.query(Payment)
            .filter(Payment.booking_id == confirmed.id)
            .order_by(Payment.created_at.desc())
            .first()
        )
        return _serialize_booking(confirmed, config=domain_engine.config, payment=payment)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@public_router.post("/bookings/{booking_id}/cancel")
def cancel_booking_v1(
    booking_id: uuid.UUID,
    request: Request,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    _assert_booking_access(booking, current_user)
    domain_engine = engines.get(booking.domain)
    if not domain_engine:
        db.rollback()
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    try:
        cancelled = domain_engine.cancel(db, booking_id, booking=booking)
        payment = (
            db.query(Payment)
            .filter(Payment.booking_id == cancelled.id, Payment.status == "verified")
            .order_by(Payment.created_at.desc())
            .first()
        )
        if payment:
            payment.status = "refunded"
        db.commit()
        return _serialize_booking(cancelled, config=domain_engine.config, payment=payment)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@public_router.post("/bookings/{booking_id}/reschedule")
def reschedule_booking_v1(
    booking_id: uuid.UUID,
    payload: RescheduleRequest,
    request: Request,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    booking = db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    _assert_booking_access(booking, current_user)
    domain_engine = engines.get(booking.domain)
    if not domain_engine:
        raise HTTPException(status_code=400, detail="Unknown domain on booking")

    try:
        updated = domain_engine.reschedule(
            db, booking_id, payload.new_resource_id, provider=payload.provider
        )
        db.commit()
        return _serialize_booking(updated, config=domain_engine.config)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@public_router.get("/queue/{message_id}")
def get_queue_status_v1(message_id: str):
    status_data = queue_client_instance.get_status(message_id)
    if not status_data:
        raise HTTPException(status_code=404, detail="Queue message not found")
    return {"message_id": message_id, **status_data}


@public_router.get("/stream/availability/{domain_name}")
async def stream_availability(
    domain_name: str,
    request: Request,
    date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    session_factory = request.app.state.session_local
    filters = {
        k: v
        for k, v in {"date": date, "start_date": start_date, "end_date": end_date}.items()
        if v is not None
    }

    async def event_generator():
        last_digest = None
        ticks = 0
        try:
            while True:
                if await request.is_disconnected():
                    break
                db = session_factory()
                try:
                    data = eng.get_availability(db, **filters)
                finally:
                    db.close()

                payload_str = json.dumps(data, default=str)
                if payload_str != last_digest:
                    last_digest = payload_str
                    yield f"data: {payload_str}\n\n"
                elif ticks % 5 == 0:
                    yield f": ping {int(time.time())}\n\n"

                ticks += 1
                await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ──────────────────────────────────────────────────────────────────────
# Admin Auth (separate login rejecting non-admin accounts)
# ──────────────────────────────────────────────────────────────────────


@admin_auth_router.post("/login", response_model=TokenResponse)
def admin_login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, "admin_login")
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled")
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator privileges required")

    _record_audit(db, str(user.id), "admin", "admin_login", "user", str(user.id), {"email": user.email})
    db.commit()

    token = create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})
    refresh = create_refresh_token(str(user.id), user.role)
    return TokenResponse(access_token=token, refresh_token=refresh, user=_serialize_user(user))


@admin_auth_router.post("/refresh", response_model=TokenResponse)
def admin_refresh(payload: RefreshTokenRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(request, "admin_refresh")
    user, new_access, new_refresh = rotate_refresh_token(payload.refresh_token, db, require_role="admin")
    return TokenResponse(access_token=new_access, refresh_token=new_refresh, user=_serialize_user(user))


@admin_auth_router.get("/me", response_model=UserResponse)
def admin_me(current_admin: User = Depends(require_admin)):
    return _serialize_user(current_admin)


@admin_router.post("/stream-ticket", response_model=StreamTicketResponse)
def issue_admin_stream_ticket(current_admin: User = Depends(require_admin)):
    ticket = create_sse_ticket(str(current_admin.id), ttl_secs=60)
    return StreamTicketResponse(ticket=ticket, expires_in=60)


# ──────────────────────────────────────────────────────────────────────
# Admin Operations & Telemetry Endpoints
# ──────────────────────────────────────────────────────────────────────


def _collect_rate_limit_snapshot() -> Dict[str, Any]:
    cfg = get_rate_limit_config()
    counters: Dict[str, Any] = {}
    adaptive_limits: Dict[str, int] = {}
    redis_connected = False
    try:
        r = _get_redis()
        r.ping()
        redis_connected = True
        for key in r.keys("rl:*"):
            val = r.get(key)
            if key.startswith("rl:limit:"):
                adaptive_limits[key] = int(val) if val is not None else 0
                counters[key] = int(val) if val is not None else 0
            elif not key.startswith("rl:config:"):
                counters[key] = int(val) if val is not None else 0
    except Exception:
        redis_connected = False

    lats = list(accumulator.latencies_ms)
    tot = accumulator.total_count
    errs = accumulator.error_count
    p99 = 0.0
    if lats:
        lats_sorted = sorted(lats)
        p99 = round(lats_sorted[min(int(len(lats_sorted) * 0.99), len(lats_sorted) - 1)], 2)
    err_rate = round(errs / tot, 4) if tot > 0 else 0.0

    return {
        "strategy": cfg["strategy"],
        "window_secs": cfg["window_secs"],
        "limits": cfg["limits"],
        "config": cfg,
        "counters": counters,
        "adaptive_limits": adaptive_limits,
        "redis_connected": redis_connected,
        "signals": {
            "p99_latency_ms": p99,
            "error_rate": err_rate,
        },
    }


async def _safe_queue_depths(queue_names: List[str]) -> Dict[str, int]:
    depths: Dict[str, int] = {}
    for qname in queue_names:
        try:
            depths[qname] = int(
                await asyncio.wait_for(queue_client_instance._async_get_depth(qname), timeout=1.5)
            )
        except Exception:
            depths[qname] = 0
    return depths


async def _build_admin_overview(db: Session, engines: Dict[str, BookingEngine]) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    per_domain: Dict[str, Dict[str, int]] = {}

    for d in sorted(engines.keys()):
        total = db.query(func.count(Booking.id)).filter(Booking.domain == d).scalar() or 0
        pending = (
            db.query(func.count(Booking.id))
            .filter(Booking.domain == d, Booking.status == "pending", Booking.hold_expires_at > now)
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
            "domain": d,
            "display_name": engines[d].config.display_name or d,
            "booking_type": engines[d].config.booking_type,
            "total": total,
            "pending": pending,
            "confirmed": confirmed,
            "cancelled": cancelled,
            "expired": expired,
        }

    total_bookings = sum(v["total"] for v in per_domain.values())
    active_holds = sum(v["pending"] for v in per_domain.values())
    confirmed_total = sum(v["confirmed"] for v in per_domain.values())
    cancelled_total = sum(v["cancelled"] for v in per_domain.values())
    expired_total = sum(v["expired"] for v in per_domain.values())

    queue_domains = list(engines.keys()) + ["fraud_scoring"]
    queue_depths = await _safe_queue_depths(queue_domains)
    total_queue_depth = sum(queue_depths.values())

    total_scores = db.query(func.count(FraudScore.id)).scalar() or 0
    blocked_count = (
        db.query(func.count(FraudScore.id))
        .filter(FraudScore.pre_filter_result == "block")
        .scalar()
        or 0
    )
    flagged_count = (
        db.query(func.count(FraudScore.id))
        .filter(FraudScore.pre_filter_result == "flag")
        .scalar()
        or 0
    )
    alerts_count = db.query(func.count(AnomalyAlert.id)).scalar() or 0

    verified_rev = (
        db.query(func.coalesce(func.sum(Payment.amount), 0.0))
        .filter(Payment.status == "verified")
        .scalar()
        or 0.0
    )
    refunded_rev = (
        db.query(func.coalesce(func.sum(Payment.amount), 0.0))
        .filter(Payment.status == "refunded")
        .scalar()
        or 0.0
    )
    payment_count = db.query(func.count(Payment.id)).scalar() or 0

    total_users = db.query(func.count(User.id)).scalar() or 0
    active_users = db.query(func.count(User.id)).filter(User.is_active == True).scalar() or 0

    recent_rows = db.query(Booking).order_by(Booking.created_at.desc()).limit(10).all()
    recent_bookings = [
        _serialize_booking(b, config=engines[b.domain].config if b.domain in engines else None)
        for b in recent_rows
    ]
    recent_alert_rows = db.query(AnomalyAlert).order_by(AnomalyAlert.detected_at.desc()).limit(10).all()
    recent_anomalies = [
        {
            "id": str(a.id),
            "detected_at": ensure_tzaware(a.detected_at).isoformat() if a.detected_at else None,
            "scope": a.scope,
            "anomaly_type": a.anomaly_type,
            "severity": a.severity,
            "details": a.details or {},
        }
        for a in recent_alert_rows
    ]

    all_for_series = db.query(Booking).order_by(Booking.created_at.asc()).limit(1000).all()
    series_buckets: Dict[str, Dict[str, Any]] = {}
    for b in all_for_series:
        dt = ensure_tzaware(b.created_at) or datetime.now(timezone.utc)
        key = dt.strftime("%m-%d %H:00")
        bucket = series_buckets.setdefault(
            key, {"label": key, "confirmed": 0, "pending": 0, "cancelled": 0, "expired": 0}
        )
        st = b.status if b.status in ("confirmed", "pending", "cancelled", "expired") else "pending"
        bucket[st] += 1

    return {
        "stats": {
            "total_bookings": total_bookings,
            "active_holds": active_holds,
            "pending": active_holds,
            "confirmed": confirmed_total,
            "cancelled": cancelled_total,
            "expired": expired_total,
            "domains": per_domain,
        },
        "queue": {
            "queues": queue_depths,
            "total_depth": total_queue_depth,
        },
        "queues": {
            "queues": queue_depths,
            "total_depth": total_queue_depth,
        },
        "rate_limits": _collect_rate_limit_snapshot(),
        "fraud": {
            "total_scores": total_scores,
            "blocked_count": blocked_count,
            "flagged_count": flagged_count,
            "alerts_count": alerts_count,
        },
        "anomalies_count": alerts_count,
        "recent_anomalies": recent_anomalies,
        "timeseries": list(series_buckets.values())[-24:],
        "revenue": {
            "total_verified": round(float(verified_rev), 2),
            "refunded": round(float(refunded_rev), 2),
            "payment_count": payment_count,
        },
        "users": {
            "total_users": total_users,
            "active_users": active_users,
        },
        "recent_bookings": recent_bookings,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@admin_router.get("/dashboard/overview")
async def admin_dashboard_overview(request: Request, db: Session = Depends(get_db)):
    engines = _get_engines(request)
    return await _build_admin_overview(db, engines)


@admin_router.get("/bookings")
def admin_list_bookings(
    request: Request,
    domain: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    user_id: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    query = db.query(Booking)
    if domain:
        query = query.filter(Booking.domain == domain)
    if status_filter:
        query = query.filter(Booking.status == status_filter)
    if user_id:
        query = query.filter(Booking.user_id == user_id)
    if search:
        like_term = f"%{search.strip()}%"
        query = query.filter(
            (Booking.resource_id.ilike(like_term))
            | (Booking.user_id.ilike(like_term))
            | (Booking.domain.ilike(like_term))
        )

    total = query.count()
    rows = query.order_by(Booking.created_at.desc()).offset(offset).limit(limit).all()

    bids = [b.id for b in rows]
    payments_by_bid: Dict[uuid.UUID, Payment] = {}
    if bids:
        for p in db.query(Payment).filter(Payment.booking_id.in_(bids)).all():
            payments_by_bid[p.booking_id] = p

    return {
        "bookings": [
            _serialize_booking(
                b,
                config=engines[b.domain].config if b.domain in engines else None,
                payment=payments_by_bid.get(b.id),
            )
            for b in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@admin_router.post("/bookings/{booking_id}/force-cancel")
def admin_force_cancel(
    booking_id: uuid.UUID,
    request: Request,
    body: Optional[AdminBookingActionRequest] = None,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    booking = state_store.get_booking_for_update(db, booking_id)
    if not booking:
        db.rollback()
        raise HTTPException(status_code=404, detail="Booking not found")

    prev_status = booking.status
    booking.status = "cancelled"
    payment = (
        db.query(Payment)
        .filter(Payment.booking_id == booking.id, Payment.status == "verified")
        .first()
    )
    if payment:
        payment.status = "refunded"

    _record_audit(
        db,
        str(current_admin.id),
        "admin",
        "admin_force_cancel",
        "booking",
        str(booking.id),
        {"previous_status": prev_status, "reason": body.reason if body else None},
    )
    db.commit()
    cfg = engines[booking.domain].config if booking.domain in engines else None
    return _serialize_booking(booking, config=cfg, payment=payment)


@admin_router.post("/bookings/{booking_id}/force-confirm")
def admin_force_confirm(
    booking_id: uuid.UUID,
    request: Request,
    body: Optional[AdminBookingActionRequest] = None,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    booking = db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    domain_engine = _get_engine_or_404(engines, booking.domain)
    domain, resource, user_id = booking.domain, booking.resource_id, booking.user_id
    domain_lock = get_domain_lock(domain) if is_sqlite(db.get_bind()) else nullcontext()
    with domain_lock:
        if domain_engine.config.max_per_user is not None:
            state_store.acquire_scope_lock(db, "user", domain, user_id)
        state_store.acquire_resource_xact_lock(db, domain, resource)
        booking = state_store.get_booking_for_update(db, booking_id)
        if not booking or (booking.domain, booking.resource_id, booking.user_id) != (domain, resource, user_id):
            raise HTTPException(status_code=409, detail="Booking changed during confirmation")
        prev_status = booking.status
        expires = ensure_tzaware(booking.hold_expires_at)
        active = prev_status == "confirmed" or (prev_status == "pending" and expires and expires > datetime.now(timezone.utc))
        if not active:
            quantity = booking.quantity if booking.quantity is not None else 1
            try:
                state_store._check_user_limit(db, domain, user_id, quantity, domain_engine.config.max_per_user)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            others = state_store.get_active_bookings(db, domain, resource)
            dates = booking.extra_data or {}
            if domain_engine.config.booking_type == "resource_based" and dates.get("start_date") and dates.get("end_date"):
                others = [b for b in others if state_store.booking_overlaps(b, dates["start_date"], dates["end_date"])]
            used = sum(b.quantity if b.quantity is not None else 1 for b in others)
            if used + quantity > domain_engine.strategy.resource_capacity(resource):
                raise HTTPException(status_code=400, detail="Capacity limit reached")
        booking.status = "confirmed"
        _record_audit(db, str(current_admin.id), "admin", "admin_force_confirm", "booking",
                      str(booking.id), {"previous_status": prev_status, "reason": body.reason if body else None})
        db.commit()
    cfg = engines[booking.domain].config if booking.domain in engines else None
    return _serialize_booking(booking, config=cfg)


# ──────────────────────────────────────────────────────────────────────
# Admin Domain & Configuration CRUD
# ──────────────────────────────────────────────────────────────────────


@admin_router.get("/domains")
def admin_list_domains(request: Request, db: Session = Depends(get_db)):
    engines = _get_engines(request)
    items = []
    for name, eng in sorted(engines.items()):
        cfg = eng.config.model_dump()
        try:
            cfg["availability_summary"] = eng.get_availability(db).get("summary", {})
        except Exception:
            cfg["availability_summary"] = {}
        items.append(cfg)
    return {"domains": items, "total": len(items)}


@admin_router.post("/domains", status_code=status.HTTP_201_CREATED)
def admin_create_domain(
    payload: DomainConfigCreate,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    if payload.domain_name in engines:
        raise HTTPException(status_code=409, detail=f"Domain '{payload.domain_name}' already exists")

    try:
        reloaded = _save_and_reload_domain(engines, payload.domain_name, payload.model_dump(exclude_none=True))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    _record_audit(
        db, str(current_admin.id), "admin", "domain_created", "domain", payload.domain_name
    )
    db.commit()
    return reloaded.model_dump()


@admin_router.put("/domains/{domain_name}")
def admin_update_domain(
    domain_name: str,
    payload: DomainConfigUpdate,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    merged = eng.config.model_dump()
    updates = payload.model_dump(exclude_unset=True)
    merged.update(updates)

    try:
        reloaded = _save_and_reload_domain(engines, domain_name, merged)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    _record_audit(
        db,
        str(current_admin.id),
        "admin",
        "domain_updated",
        "domain",
        domain_name,
        {"updated_fields": list(updates.keys())},
    )
    db.commit()
    return reloaded.model_dump()


@admin_router.get("/configurations")
def admin_list_configurations(request: Request):
    engines = _get_engines(request)
    with open(FRAUD_RULES_PATH, "r") as f:
        fraud_rules = yaml.safe_load(f)
    with open(ANOMALY_RULES_PATH, "r") as f:
        anomaly_rules = yaml.safe_load(f)

    domain_list = [eng.config.model_dump() for _, eng in sorted(engines.items())]
    return {
        "configurations": domain_list,
        "domains": domain_list,
        "rate_limits": get_rate_limit_config(),
        "fraud_rules": fraud_rules,
        "anomaly_rules": anomaly_rules,
    }


@admin_router.put("/configurations/{domain_name}")
def admin_update_configuration(
    domain_name: str,
    payload: DomainConfigUpdate,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return admin_update_domain(domain_name, payload, request, current_admin, db)


# ──────────────────────────────────────────────────────────────────────
# Strategy-Specific Admin Management (Seats / Capacity / Slots / Resources / Inventory)
# ──────────────────────────────────────────────────────────────────────


@admin_router.get("/seats/{domain_name}")
def admin_get_seats(domain_name: str, request: Request, db: Session = Depends(get_db)):
    eng = _get_engine_or_404(_get_engines(request), domain_name)
    return {
        "domain": domain_name,
        "seat_layout": eng.config.seat_layout or {},
        "availability": eng.get_availability(db),
    }


@admin_router.put("/seats/{domain_name}")
def admin_update_seats(
    domain_name: str,
    payload: SeatLayoutUpdateRequest,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    merged = eng.config.model_dump()
    merged["seat_layout"] = payload.seat_layout
    reloaded = _save_and_reload_domain(engines, domain_name, merged)
    _record_audit(db, str(current_admin.id), "admin", "seats_layout_updated", "domain", domain_name)
    db.commit()
    return {"domain": domain_name, "seat_layout": reloaded.seat_layout}


@admin_router.get("/capacity/{domain_name}")
def admin_get_capacity(domain_name: str, request: Request, db: Session = Depends(get_db)):
    eng = _get_engine_or_404(_get_engines(request), domain_name)
    return {
        "domain": domain_name,
        "max_capacity": eng.config.max_capacity,
        "capacity_mode": eng.config.capacity_mode,
        "overbooking_tolerance_percent": eng.config.overbooking_tolerance_percent,
        "max_per_user": eng.config.max_per_user,
        "resources": eng.config.resources or [],
        "availability": eng.get_availability(db),
    }


@admin_router.put("/capacity/{domain_name}")
def admin_update_capacity(
    domain_name: str,
    payload: CapacityUpdateRequest,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    merged = eng.config.model_dump()
    updates = payload.model_dump(exclude_unset=True)
    merged.update(updates)
    reloaded = _save_and_reload_domain(engines, domain_name, merged)
    _record_audit(db, str(current_admin.id), "admin", "capacity_updated", "domain", domain_name, updates)
    db.commit()
    return reloaded.model_dump()


@admin_router.get("/slots/{domain_name}")
def admin_get_slots(
    domain_name: str,
    request: Request,
    date: Optional[str] = None,
    db: Session = Depends(get_db),
):
    eng = _get_engine_or_404(_get_engines(request), domain_name)
    filters = {"date": date} if date else {}
    return {
        "domain": domain_name,
        "slot_config": eng.config.slot_config or {},
        "availability": eng.get_availability(db, **filters),
    }


@admin_router.put("/slots/{domain_name}")
def admin_update_slots(
    domain_name: str,
    payload: SlotConfigUpdateRequest,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    merged = eng.config.model_dump()
    merged["slot_config"] = payload.slot_config
    reloaded = _save_and_reload_domain(engines, domain_name, merged)
    _record_audit(db, str(current_admin.id), "admin", "slots_updated", "domain", domain_name)
    db.commit()
    return {"domain": domain_name, "slot_config": reloaded.slot_config}


@admin_router.get("/resources/{domain_name}")
def admin_get_resources(domain_name: str, request: Request, db: Session = Depends(get_db)):
    eng = _get_engine_or_404(_get_engines(request), domain_name)
    return {
        "domain": domain_name,
        "resources": eng.config.resources or [],
        "availability": eng.get_availability(db),
    }


@admin_router.put("/resources/{domain_name}")
def admin_update_resources(
    domain_name: str,
    payload: ResourcesUpdateRequest,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    merged = eng.config.model_dump()
    merged["resources"] = payload.resources
    reloaded = _save_and_reload_domain(engines, domain_name, merged)
    _record_audit(db, str(current_admin.id), "admin", "resources_updated", "domain", domain_name)
    db.commit()
    return {"domain": domain_name, "resources": reloaded.resources}


@admin_router.get("/inventory/{domain_name}")
def admin_get_inventory(domain_name: str, request: Request, db: Session = Depends(get_db)):
    eng = _get_engine_or_404(_get_engines(request), domain_name)
    return {
        "domain": domain_name,
        "inventory_items": eng.config.inventory_items or [],
        "availability": eng.get_availability(db),
    }


@admin_router.put("/inventory/{domain_name}")
def admin_update_inventory(
    domain_name: str,
    payload: InventoryUpdateRequest,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    engines = _get_engines(request)
    eng = _get_engine_or_404(engines, domain_name)
    merged = eng.config.model_dump()
    merged["inventory_items"] = payload.inventory_items
    reloaded = _save_and_reload_domain(engines, domain_name, merged)
    _record_audit(db, str(current_admin.id), "admin", "inventory_updated", "domain", domain_name)
    db.commit()
    return {"domain": domain_name, "inventory_items": reloaded.inventory_items}


# ──────────────────────────────────────────────────────────────────────
# Queue, Rate Limits, Analytics, Fraud, Health, Users, Audit, Settings
# ──────────────────────────────────────────────────────────────────────


@admin_router.get("/queue")
async def admin_queue_monitor(request: Request):
    engines = _get_engines(request)
    domains = list(engines.keys()) + ["fraud_scoring"]
    depths = await _safe_queue_depths(domains)

    jobs: List[Dict[str, Any]] = []
    status_counts = {"queued": 0, "processing": 0, "reserved": 0, "confirmed": 0, "failed": 0}
    try:
        r = _get_redis()
        for key in r.keys("mq:status:*")[:100]:
            msg_id = key.split("mq:status:", 1)[1]
            data = r.hgetall(key)
            st = data.get("status", "unknown")
            if st in status_counts:
                status_counts[st] += 1
            elif st.startswith("failed"):
                status_counts["failed"] += 1
            jobs.append({"message_id": msg_id, **data})
    except Exception:
        pass

    return {
        "queues": depths,
        "total_depth": sum(depths.values()),
        "status_counts": status_counts,
        "summary": {
            "waiting": status_counts["queued"] + sum(depths.values()),
            "processing": status_counts["processing"],
            "completed": status_counts["reserved"] + status_counts["confirmed"],
            "failed": status_counts["failed"],
        },
        "recent_jobs": jobs,
        "recent_messages": jobs,
    }


@admin_router.get("/rate-limits")
def admin_get_rate_limits():
    return _collect_rate_limit_snapshot()


@admin_router.put("/rate-limits/config")
@admin_router.post("/rate-limits/config")
def admin_update_rate_limits(
    payload: RateLimitConfigUpdate,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    updated = update_rate_limit_config(
        window_secs=payload.window_secs,
        limits=payload.limits,
        strategy=payload.strategy,
    )
    _record_audit(
        db,
        str(current_admin.id),
        "admin",
        "rate_limit_config_updated",
        "rate_limits",
        "global",
        updated,
    )
    db.commit()
    return updated


@admin_router.get("/analytics")
def admin_analytics(request: Request, db: Session = Depends(get_db)):
    engines = _get_engines(request)
    rows = db.query(Booking).order_by(Booking.created_at.asc()).all()
    payments = db.query(Payment).all()

    rev_by_domain: Dict[str, float] = {}
    verified_total = 0.0
    booking_domain_map = {b.id: b.domain for b in rows}
    for p in payments:
        if p.status == "verified":
            verified_total += float(p.amount)
            dom = booking_domain_map.get(p.booking_id, "unknown")
            rev_by_domain[dom] = round(rev_by_domain.get(dom, 0.0) + float(p.amount), 2)

    buckets: Dict[str, Dict[str, int]] = {}
    status_breakdown: Dict[str, int] = {"pending": 0, "confirmed": 0, "cancelled": 0, "expired": 0}
    domain_stats: Dict[str, Dict[str, Any]] = {}
    type_dist: Dict[str, int] = {}

    for b in rows:
        dt = ensure_tzaware(b.created_at) or datetime.now(timezone.utc)
        bucket_key = dt.strftime("%Y-%m-%d %H:00")
        bucket = buckets.setdefault(
            bucket_key, {"timestamp": bucket_key, "total": 0, "confirmed": 0, "cancelled": 0, "expired": 0, "pending": 0}
        )
        bucket["total"] += 1
        st = b.status if b.status in ("pending", "confirmed", "cancelled", "expired") else "pending"
        bucket[st] += 1
        status_breakdown[st] = status_breakdown.get(st, 0) + 1

        d_entry = domain_stats.setdefault(
            b.domain,
            {"domain": b.domain, "total": 0, "confirmed": 0, "cancelled": 0, "expired": 0, "pending": 0, "revenue": 0.0},
        )
        d_entry["total"] += 1
        d_entry[st] += 1
        d_entry["revenue"] = rev_by_domain.get(b.domain, 0.0)

        btype = engines[b.domain].config.booking_type if b.domain in engines else "unknown"
        type_dist[btype] = type_dist.get(btype, 0) + 1

    domain_performance = []
    for d_entry in domain_stats.values():
        tot = d_entry["total"]
        d_entry["conversion_rate"] = round((d_entry["confirmed"] / tot) * 100.0, 1) if tot else 0.0
        domain_performance.append(d_entry)

    total_count = len(rows)
    confirmed_count = status_breakdown["confirmed"]
    cancelled_count = status_breakdown["cancelled"]

    return {
        "totals": {
            "total_bookings": total_count,
            "confirmed": confirmed_count,
            "cancelled": cancelled_count,
            "expired": status_breakdown["expired"],
            "pending": status_breakdown["pending"],
            "confirmation_rate": round((confirmed_count / total_count) * 100.0, 1) if total_count else 0.0,
            "cancellation_rate": round((cancelled_count / total_count) * 100.0, 1) if total_count else 0.0,
            "total_revenue": round(verified_total, 2),
        },
        "bookings_over_time": list(buckets.values())[-48:],
        "domain_performance": domain_performance,
        "booking_type_distribution": [
            {"booking_type": k, "count": v} for k, v in type_dist.items()
        ],
        "status_breakdown": status_breakdown,
    }


@admin_router.get("/fraud")
def admin_fraud_dashboard(db: Session = Depends(get_db)):
    scores = db.query(FraudScore).order_by(FraudScore.created_at.desc()).limit(100).all()
    alerts = db.query(AnomalyAlert).order_by(AnomalyAlert.detected_at.desc()).limit(100).all()

    with open(FRAUD_RULES_PATH, "r") as f:
        rules = yaml.safe_load(f)

    scores_list = [
        {
            "id": str(s.id),
            "booking_id": str(s.booking_id) if s.booking_id else None,
            "pre_filter_result": s.pre_filter_result,
            "ml_score": s.ml_score, "scoring_stage": s.scoring_stage or ("gemini" if s.llm_score is not None else "rules" if s.pre_filter_result != "flag" else "pending"),
            "ml_details": s.ml_details,
            "llm_score": s.llm_score,
            "llm_reasoning": s.llm_reasoning,
            "scored_at": ensure_tzaware(s.scored_at).isoformat() if s.scored_at else None,
            "created_at": ensure_tzaware(s.created_at).isoformat() if s.created_at else None,
        }
        for s in scores
    ]
    alerts_list = [
        {
            "id": str(a.id),
            "detected_at": ensure_tzaware(a.detected_at).isoformat() if a.detected_at else None,
            "scope": a.scope,
            "anomaly_type": a.anomaly_type,
            "severity": a.severity,
            "details": a.details or {},
            "acknowledged": bool((a.details or {}).get("acknowledged", False)),
        }
        for a in alerts
    ]
    blacklist_list = list(rules.get("pre_filter", {}).get("blacklisted_users", []))

    return {
        "scores": scores_list,
        "fraud_scores": scores_list,
        "alerts": alerts_list,
        "anomaly_alerts": alerts_list,
        "rules": rules,
        "thresholds": {**rules.get("llm_scorer", {}), **rules.get("random_forest", {})},
        "blacklist": blacklist_list,
        "blacklisted_users": blacklist_list,
    }


@admin_router.post("/fraud/blacklist")
def admin_update_blacklist(
    payload: BlacklistUpdateRequest,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    with open(FRAUD_RULES_PATH, "r") as f:
        rules = yaml.safe_load(f)

    blacklist: List[str] = list(rules.get("pre_filter", {}).get("blacklisted_users", []))
    uid = payload.user_id.strip()
    if payload.action == "add":
        if uid not in blacklist:
            blacklist.append(uid)
    else:
        blacklist = [u for u in blacklist if u != uid]

    rules.setdefault("pre_filter", {})["blacklisted_users"] = blacklist
    with open(FRAUD_RULES_PATH, "w") as f:
        yaml.safe_dump(rules, f, sort_keys=False)

    fraud_pre_filter.RULES = rules
    _record_audit(
        db,
        str(current_admin.id),
        "admin",
        f"blacklist_{payload.action}",
        "fraud_rules",
        uid,
        {"reason": payload.reason},
    )
    db.commit()
    return {"blacklist": blacklist}


@admin_router.post("/fraud/alerts/{alert_id}/ack")
def admin_ack_alert(
    alert_id: uuid.UUID,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    alert = db.query(AnomalyAlert).filter(AnomalyAlert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Anomaly alert not found")

    details = dict(alert.details or {})
    details["acknowledged"] = True
    details["acknowledged_by"] = current_admin.email
    details["acknowledged_at"] = datetime.now(timezone.utc).isoformat()
    alert.details = details

    _record_audit(db, str(current_admin.id), "admin", "alert_acknowledged", "anomaly_alert", str(alert.id))
    db.commit()
    return {
        "id": str(alert.id),
        "acknowledged": True,
        "details": alert.details,
    }


@admin_router.get("/system/health")
def admin_system_health(request: Request, db: Session = Depends(get_db)):
    engines = _get_engines(request)
    bind = db.get_bind()
    dialect = getattr(getattr(bind, "dialect", None), "name", "sqlite")

    db_ok = False
    db_latency_ms = None
    try:
        t0 = time.perf_counter()
        db.execute(text("SELECT 1"))
        db_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        db_ok = True
    except Exception:
        db_ok = False

    redis_ok = False
    redis_latency_ms = None
    redis_client = None
    try:
        t0 = time.perf_counter()
        redis_client = _get_redis()
        redis_client.ping()
        redis_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        redis_ok = True
    except Exception:
        redis_ok = False

    rmq_conn = getattr(queue_client_instance, "_connection", None)
    rmq_ok = bool(rmq_conn is not None and not rmq_conn.is_closed)

    embedded_workers = os.getenv("EMBEDDED_WORKERS", "true").lower() == "true"
    if embedded_workers:
        bg_tasks = getattr(request.app.state, "bg_tasks", {})
        workers: Dict[str, Any] = {
            "mode": "embedded",
            **{
                name: {
                    "status": (
                        "failed"
                        if (task.done() and not task.cancelled() and task.exception())
                        else ("stopped" if task.done() else "running")
                    ),
                    "running": not task.done(),
                    "cancelled": task.cancelled(),
                    "error": str(task.exception()) if (task.done() and not task.cancelled() and task.exception()) else None,
                }
                for name, task in bg_tasks.items()
            },
        }
    else:
        hb_data: Optional[Dict[str, Any]] = None
        if redis_client is not None:
            try:
                raw_hb = redis_client.get("worker:heartbeat")
                if raw_hb:
                    hb_data = json.loads(raw_hb)
            except Exception:
                hb_data = None
        hb_alive = bool(hb_data)
        workers = {
            "mode": "standalone",
            "heartbeat_present": hb_alive,
            "heartbeat": hb_data,
            "standalone_worker": {
                "status": "running" if hb_alive else "down",
                "running": hb_alive,
                "detail": (
                    f"pid={hb_data.get('pid')} workers={hb_data.get('worker_count')}"
                    if hb_data
                    else "No active Redis worker:heartbeat"
                ),
            },
        }

    lats = list(accumulator.latencies_ms)
    tot = accumulator.total_count
    errs = accumulator.error_count
    p99 = 0.0
    if lats:
        lats_sorted = sorted(lats)
        p99 = round(lats_sorted[min(int(len(lats_sorted) * 0.99), len(lats_sorted) - 1)], 2)
    err_rate = round(errs / tot, 4) if tot > 0 else 0.0
    started_at = getattr(request.app.state, "started_at", None)
    uptime_secs = round(time.time() - started_at, 1) if started_at else None

    db_info = {
        "status": "up" if db_ok else "down",
        "engine": dialect,
        "dialect": dialect,
        "detail": "SQLite WAL" if dialect == "sqlite" else f"{dialect} (pool_pre_ping)",
        "latency_ms": db_latency_ms,
    }

    overall = "healthy" if (db_ok and redis_ok and rmq_ok) else "degraded"
    return {
        "status": overall,
        "uptime_secs": uptime_secs,
        "database": db_info,
        "services": {
            "backend": {"status": "up", "detail": "FastAPI Uvicorn"},
            "database": db_info,
            "redis": {"status": "up" if redis_ok else "down", "latency_ms": redis_latency_ms},
            "rabbitmq": {"status": "up" if rmq_ok else "down"},
        },
        "workers": workers,
        "domains_loaded": sorted(engines.keys()),
        "metrics": {
            "p99_latency_ms": p99,
            "error_rate": err_rate,
            "buffered_requests": tot,
            "buffered_errors": errs,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@admin_router.get("/users")
def admin_list_users(db: Session = Depends(get_db)):
    rows = db.query(User).order_by(User.created_at.desc()).all()
    return {"users": [_serialize_user(u) for u in rows], "total": len(rows)}


@admin_router.patch("/users/{user_id}", response_model=UserResponse)
def admin_update_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    if target.id == current_admin.id and (
        payload.is_active is False or (payload.role is not None and payload.role != "admin")
    ):
        raise HTTPException(status_code=400, detail="Cannot deactivate or demote your own admin account")

    if payload.role is not None:
        target.role = payload.role
    if payload.is_active is not None:
        target.is_active = payload.is_active
    if payload.name is not None:
        target.name = payload.name.strip()

    _record_audit(
        db,
        str(current_admin.id),
        "admin",
        "admin_user_updated",
        "user",
        str(target.id),
        payload.model_dump(exclude_unset=True),
    )
    db.commit()
    db.refresh(target)
    return _serialize_user(target)


@admin_router.get("/audit-logs")
def admin_get_audit_logs(
    action: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    rows = query.order_by(AuditLog.created_at.desc()).limit(limit).all()
    return {
        "logs": [
            {
                "id": str(r.id),
                "actor_id": r.actor_id,
                "actor_role": r.actor_role,
                "action": r.action,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "details": r.details or {},
                "created_at": ensure_tzaware(r.created_at).isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "total": len(rows),
    }


@admin_router.get("/settings")
def admin_get_settings():
    with open(FRAUD_RULES_PATH, "r") as f:
        fraud_rules = yaml.safe_load(f)
    with open(ANOMALY_RULES_PATH, "r") as f:
        anomaly_rules = yaml.safe_load(f)
    rl_cfg = get_rate_limit_config()

    return {
        "rate_limit_strategy": rl_cfg["strategy"],
        "rate_limit_window_secs": rl_cfg["window_secs"],
        "rate_limits": rl_cfg["limits"],
        "fraud_cancel_threshold": fraud_rules.get("llm_scorer", {}).get("cancel_threshold", 0.8),
        "impossible_travel_threshold": fraud_rules.get("pre_filter", {}).get("impossible_travel_threshold", 0.1),
        "anomaly_min_volume": anomaly_rules.get("thresholds", {}).get("min_volume", 10),
    }


@admin_router.put("/settings")
def admin_update_settings(
    payload: PlatformSettingsUpdate,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if payload.rate_limit_strategy is not None:
        update_rate_limit_config(strategy=payload.rate_limit_strategy)

    if payload.fraud_cancel_threshold is not None or payload.impossible_travel_threshold is not None:
        with open(FRAUD_RULES_PATH, "r") as f:
            fraud_rules = yaml.safe_load(f)
        if payload.fraud_cancel_threshold is not None:
            fraud_rules.setdefault("llm_scorer", {})["cancel_threshold"] = payload.fraud_cancel_threshold
        if payload.impossible_travel_threshold is not None:
            fraud_rules.setdefault("pre_filter", {})["impossible_travel_threshold"] = payload.impossible_travel_threshold
        with open(FRAUD_RULES_PATH, "w") as f:
            yaml.safe_dump(fraud_rules, f, sort_keys=False)
        fraud_pre_filter.RULES = fraud_rules

    if payload.anomaly_min_volume is not None:
        with open(ANOMALY_RULES_PATH, "r") as f:
            anomaly_rules = yaml.safe_load(f)
        anomaly_rules.setdefault("thresholds", {})["min_volume"] = payload.anomaly_min_volume
        with open(ANOMALY_RULES_PATH, "w") as f:
            yaml.safe_dump(anomaly_rules, f, sort_keys=False)

    _record_audit(
        db,
        str(current_admin.id),
        "admin",
        "platform_settings_updated",
        "settings",
        "platform",
        payload.model_dump(exclude_unset=True),
    )
    db.commit()
    return admin_get_settings()


@admin_stream_router.get("/stream")
async def admin_telemetry_stream(
    request: Request,
    ticket: Optional[str] = Query(default=None),
):
    user_id = consume_sse_ticket(ticket)
    engines = _get_engines(request)
    session_factory = request.app.state.session_local

    # Verify the ticket owner is still an active admin
    check_db = session_factory()
    try:
        user_uuid = uuid.UUID(user_id)
        admin_user = check_db.query(User).filter(User.id == user_uuid).first()
        if not admin_user or not admin_user.is_active or admin_user.role != "admin":
            raise HTTPException(status_code=403, detail="Administrator access required")
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid SSE ticket subject")
    finally:
        check_db.close()

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                db = session_factory()
                try:
                    overview = await _build_admin_overview(db, engines)
                finally:
                    db.close()

                yield f"data: {json.dumps(overview, default=str)}\n\n"
                await asyncio.sleep(3.0)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
