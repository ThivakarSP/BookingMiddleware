from datetime import datetime, timezone
import uuid
from typing import Optional
from sqlalchemy import select, and_, or_, func
from sqlalchemy.orm import Session
from src.data.models import Booking, ensure_tzaware

def create_booking_atomic(session: Session, new_booking: Booking, max_allowed: int) -> bool:
    """
    Atomically checks the active booking count for a resource and inserts the new booking
    if the capacity allows. Uses with_for_update() to lock existing active bookings
    for the resource.
    """
    now = datetime.now(timezone.utc)
    active_condition = or_(
        Booking.status == 'confirmed',
        and_(Booking.status == 'pending', Booking.hold_expires_at > now)
    )
    
    # 1. Lock existing active bookings to prevent concurrent modification
    stmt = select(Booking.id).where(
        Booking.domain == new_booking.domain,
        Booking.resource_id == new_booking.resource_id,
        active_condition
    ).with_for_update()
    
    locked_rows = session.scalars(stmt).all()
    
    # 2. Check capacity
    if len(locked_rows) >= max_allowed:
        return False
        
    # 3. Create the new booking
    session.add(new_booking)
    session.flush()
    return True

def get_booking_for_update(session: Session, booking_id: uuid.UUID) -> Optional[Booking]:
    booking = session.scalars(
        select(Booking).where(Booking.id == booking_id).with_for_update()
    ).first()
    # Ensure tz-aware datetimes on fetched booking
    if booking:
        booking.hold_expires_at = ensure_tzaware(booking.hold_expires_at)
        booking.created_at = ensure_tzaware(booking.created_at)
        booking.updated_at = ensure_tzaware(booking.updated_at)
    return booking

def get_active_bookings_count(session: Session, domain: str, resource_id: str) -> int:
    now = datetime.now(timezone.utc)
    active_condition = or_(
        Booking.status == 'confirmed',
        and_(Booking.status == 'pending', Booking.hold_expires_at > now)
    )
    
    stmt = select(Booking.id).where(
        Booking.domain == domain,
        Booking.resource_id == resource_id,
        active_condition
    )
    return len(session.scalars(stmt).all())
