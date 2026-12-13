from datetime import datetime, timezone
import uuid
from typing import Any, Dict, List, Optional
from sqlalchemy import select, and_, or_, text, update as sa_update
from sqlalchemy.orm import Session
from src.data.models import Booking, ensure_tzaware


def _booking_qty(booking: Booking) -> int:
    return booking.quantity if booking.quantity is not None else 1


def _active_condition(now: Optional[datetime] = None):
    if now is None:
        now = datetime.now(timezone.utc)
    return or_(
        Booking.status == 'confirmed',
        and_(Booking.status == 'pending', Booking.hold_expires_at > now),
    )


def _parse_iso_dt(value: str) -> datetime:
    """Parse an ISO date (YYYY-MM-DD) or datetime string into a UTC-aware datetime."""
    cleaned = value.strip()
    if len(cleaned) == 10 and cleaned[4] == '-' and cleaned[7] == '-':
        dt = datetime.fromisoformat(cleaned)
        return dt.replace(tzinfo=timezone.utc)
    dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    return ensure_tzaware(dt)  # type: ignore[return-value]


def dates_overlap(start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
    """Return True if half-open intervals [start_a, end_a) and [start_b, end_b) overlap."""
    s1, e1 = _parse_iso_dt(start_a), _parse_iso_dt(end_a)
    s2, e2 = _parse_iso_dt(start_b), _parse_iso_dt(end_b)
    return s1 < e2 and s2 < e1


def acquire_resource_xact_lock(session: Session, domain: str, resource_id: str) -> None:
    """Acquire a PostgreSQL transaction-scoped advisory lock for (domain, resource_id)."""
    bind = getattr(session, "bind", None)
    if bind is None:
        bind = session.get_bind()
    if bind is not None and getattr(getattr(bind, "dialect", None), "name", None) == "postgresql":
        lock_key = f"{domain}:{resource_id}"
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": lock_key},
        )


def _check_user_limit(
    session: Session,
    domain: str,
    user_id: str,
    requested_qty: int,
    max_per_user: Optional[int],
) -> None:
    if max_per_user is None:
        return
    stmt = (
        select(Booking)
        .where(
            Booking.domain == domain,
            Booking.user_id == user_id,
            _active_condition(),
        )
        .with_for_update()
    )
    user_bookings = session.scalars(stmt).all()
    current_user_qty = sum(_booking_qty(b) for b in user_bookings)
    if current_user_qty + requested_qty > max_per_user:
        raise ValueError(f"Per-user limit of {max_per_user} exceeded")


def get_by_idempotency_key(
    session: Session, domain: str, idempotency_key: str
) -> Optional[Booking]:
    booking = session.scalars(
        select(Booking).where(
            Booking.domain == domain,
            Booking.idempotency_key == idempotency_key,
        )
    ).first()
    if booking:
        booking.hold_expires_at = ensure_tzaware(booking.hold_expires_at)
        booking.created_at = ensure_tzaware(booking.created_at)
        booking.updated_at = ensure_tzaware(booking.updated_at)
    return booking


def create_booking_atomic(
    session: Session,
    new_booking: Booking,
    max_allowed: int,
    max_per_user: Optional[int] = None,
) -> bool:
    """
    Atomically checks the active booking quantity for a resource and inserts
    the new booking if capacity (and optional per-user limit) allows.
    Uses with_for_update() to lock existing active bookings for the resource.
    """
    requested_qty = _booking_qty(new_booking)
    if requested_qty < 1:
        raise ValueError("Quantity must be at least 1")

    _check_user_limit(session, new_booking.domain, new_booking.user_id, requested_qty, max_per_user)
    acquire_resource_xact_lock(session, new_booking.domain, new_booking.resource_id)

    stmt = (
        select(Booking)
        .where(
            Booking.domain == new_booking.domain,
            Booking.resource_id == new_booking.resource_id,
            _active_condition(),
        )
        .with_for_update()
    )
    active_bookings = session.scalars(stmt).all()
    current_qty = sum(_booking_qty(b) for b in active_bookings)

    if current_qty + requested_qty > max_allowed:
        return False

    session.add(new_booking)
    session.flush()
    return True


def create_batch_bookings_atomic(
    session: Session,
    new_bookings: List[Booking],
    max_allowed: int,
    max_per_user: Optional[int] = None,
) -> List[Booking]:
    """Atomically reserve multiple resources in a single transaction."""
    if not new_bookings:
        raise ValueError("At least one resource_id is required")

    domain = new_bookings[0].domain
    user_id = new_bookings[0].user_id
    resource_ids = [b.resource_id for b in new_bookings]
    if len(set(resource_ids)) != len(resource_ids):
        raise ValueError("Duplicate resource_ids in batch reservation")

    total_requested = sum(_booking_qty(b) for b in new_bookings)
    _check_user_limit(session, domain, user_id, total_requested, max_per_user)
    for rid in sorted(set(resource_ids)):
        acquire_resource_xact_lock(session, domain, rid)

    stmt = (
        select(Booking)
        .where(
            Booking.domain == domain,
            Booking.resource_id.in_(resource_ids),
            _active_condition(),
        )
        .with_for_update()
    )
    active_bookings = session.scalars(stmt).all()
    usage_by_resource: Dict[str, int] = {}
    for b in active_bookings:
        usage_by_resource[b.resource_id] = usage_by_resource.get(b.resource_id, 0) + _booking_qty(b)

    for b in new_bookings:
        if usage_by_resource.get(b.resource_id, 0) + _booking_qty(b) > max_allowed:
            raise ValueError(f"Capacity limit reached for {b.resource_id}")

    for b in new_bookings:
        session.add(b)
    session.flush()
    return new_bookings


def create_resource_booking_atomic(
    session: Session,
    new_booking: Booking,
    start_date: str,
    end_date: str,
    max_allowed: int = 1,
    max_per_user: Optional[int] = None,
) -> bool:
    """
    Atomically reserve a date-range resource, rejecting overlapping active bookings
    on the same resource_id.
    """
    s_dt = _parse_iso_dt(start_date)
    e_dt = _parse_iso_dt(end_date)
    if e_dt <= s_dt:
        raise ValueError("end_date must be after start_date")

    requested_qty = _booking_qty(new_booking)
    if requested_qty < 1:
        raise ValueError("Quantity must be at least 1")

    _check_user_limit(session, new_booking.domain, new_booking.user_id, requested_qty, max_per_user)
    acquire_resource_xact_lock(session, new_booking.domain, new_booking.resource_id)

    stmt = (
        select(Booking)
        .where(
            Booking.domain == new_booking.domain,
            Booking.resource_id == new_booking.resource_id,
            _active_condition(),
        )
        .with_for_update()
    )
    active_bookings = session.scalars(stmt).all()

    overlapping_qty = 0
    for b in active_bookings:
        extra = b.extra_data or {}
        b_start = extra.get("start_date")
        b_end = extra.get("end_date")
        if not b_start or not b_end:
            overlapping_qty += _booking_qty(b)
        elif dates_overlap(start_date, end_date, b_start, b_end):
            overlapping_qty += _booking_qty(b)

    if overlapping_qty + requested_qty > max_allowed:
        return False

    session.add(new_booking)
    session.flush()
    return True


def reschedule_booking_atomic(
    session: Session,
    booking_id: uuid.UUID,
    domain: str,
    new_resource_id: str,
    max_allowed: int,
    provider: Optional[str] = None,
    extra_data: Optional[Dict[str, Any]] = None,
) -> Booking:
    """Atomically move an active pending/confirmed booking to a new resource/slot."""
    booking = get_booking_for_update(session, booking_id)
    if not booking:
        raise ValueError("Booking not found")
    if booking.domain != domain:
        raise ValueError(f"Booking does not belong to domain {domain}")

    now = datetime.now(timezone.utc)
    if booking.status == 'pending':
        expires = ensure_tzaware(booking.hold_expires_at)
        if expires and expires <= now:
            booking.status = 'expired'
            session.flush()
            raise ValueError("Hold has expired")
    elif booking.status != 'confirmed':
        raise ValueError(f"Cannot reschedule booking in status {booking.status}")

    if new_resource_id != booking.resource_id:
        stmt = (
            select(Booking)
            .where(
                Booking.domain == domain,
                Booking.resource_id == new_resource_id,
                _active_condition(now),
            )
            .with_for_update()
        )
        target_active = session.scalars(stmt).all()
        current_qty = sum(_booking_qty(b) for b in target_active)
        if current_qty + _booking_qty(booking) > max_allowed:
            raise ValueError("Capacity limit reached for target slot")
        booking.resource_id = new_resource_id

    merged_extra = dict(booking.extra_data or {})
    if extra_data:
        merged_extra.update(extra_data)
    if provider is not None:
        merged_extra["provider"] = provider
    booking.extra_data = merged_extra
    session.flush()
    return booking


def get_booking_for_update(session: Session, booking_id: uuid.UUID) -> Optional[Booking]:
    booking = session.scalars(
        select(Booking).where(Booking.id == booking_id).with_for_update()
    ).first()
    if booking:
        booking.hold_expires_at = ensure_tzaware(booking.hold_expires_at)
        booking.created_at = ensure_tzaware(booking.created_at)
        booking.updated_at = ensure_tzaware(booking.updated_at)
    return booking


def get_active_bookings(
    session: Session, domain: str, resource_id: Optional[str] = None
) -> List[Booking]:
    conditions = [Booking.domain == domain, _active_condition()]
    if resource_id is not None:
        conditions.append(Booking.resource_id == resource_id)
    bookings = list(session.scalars(select(Booking).where(*conditions)).all())
    for b in bookings:
        b.hold_expires_at = ensure_tzaware(b.hold_expires_at)
        b.created_at = ensure_tzaware(b.created_at)
        b.updated_at = ensure_tzaware(b.updated_at)
    return bookings


def get_active_bookings_count(session: Session, domain: str, resource_id: str) -> int:
    bookings = get_active_bookings(session, domain, resource_id=resource_id)
    return sum(_booking_qty(b) for b in bookings)


def expire_stale_holds(session: Session, domain: Optional[str] = None) -> int:
    """Mark expired pending holds as 'expired' and return the updated count."""
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    conditions = [
        Booking.status == 'pending',
        Booking.hold_expires_at <= now_naive,
    ]
    if domain is not None:
        conditions.append(Booking.domain == domain)

    stmt = (
        sa_update(Booking)
        .where(and_(*conditions))
        .values(status='expired')
        .execution_options(synchronize_session='fetch')
    )
    result = session.execute(stmt)
    session.flush()
    return int(result.rowcount or 0)
