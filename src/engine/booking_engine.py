import re
from datetime import datetime, timedelta, timezone
import uuid
from typing import Optional
from sqlalchemy.orm import Session
from src.engine.domain_adapter import DomainConfig
from src.engine import state_store
from src.data.models import Booking

def _ensure_tz(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensure datetime is timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt

class BookingEngine:
    def __init__(self, config: DomainConfig):
        self.config = config

    def reserve(self, session: Session, resource_id: str, user_id: str, extra_data: dict = None) -> Booking:
        if not re.match(self.config.resource_id_regex, resource_id):
            raise ValueError(f"Invalid resource_id format for domain {self.config.domain_name}")
            
        max_allowed = self.config.max_capacity
        if self.config.capacity_mode == 'overbooking_allowed':
            max_allowed += int(max_allowed * (self.config.overbooking_tolerance_percent / 100.0))
            
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=self.config.hold_duration_secs)
        
        new_booking = Booking(
            domain=self.config.domain_name,
            resource_id=resource_id,
            user_id=user_id,
            status='pending',
            hold_expires_at=expires_at,
            extra_data=extra_data or {}
        )
        
        success = state_store.create_booking_atomic(session, new_booking, max_allowed)
        if not success:
            raise ValueError("Capacity limit reached")
            
        return new_booking

    def commit(self, session: Session, booking_id: uuid.UUID, booking: Optional[Booking] = None) -> Booking:
        """
        Commit a booking. If `booking` is provided, use it directly
        (avoiding a second DB fetch). Otherwise fetch it.
        """
        if booking is None:
            booking = state_store.get_booking_for_update(session, booking_id)
        if not booking:
            raise ValueError("Booking not found")
            
        if booking.status == 'pending':
            now = datetime.now(timezone.utc)
            expires = _ensure_tz(booking.hold_expires_at)
            if expires and expires <= now:
                booking.status = 'expired'
                raise ValueError("Hold has expired")
            booking.status = 'confirmed'
        elif booking.status != 'confirmed':
            raise ValueError(f"Cannot commit booking in status {booking.status}")
        return booking

    def cancel(self, session: Session, booking_id: uuid.UUID, booking: Optional[Booking] = None) -> Booking:
        """
        Cancel a booking. If `booking` is provided, use it directly.
        """
        if booking is None:
            booking = state_store.get_booking_for_update(session, booking_id)
        if not booking:
            raise ValueError("Booking not found")
            
        if self.config.cancellation_rule == 'strict_no_refunds' and booking.status == 'confirmed':
            raise ValueError("Cancellations are not allowed for this domain")
            
        booking.status = 'cancelled'
        return booking
