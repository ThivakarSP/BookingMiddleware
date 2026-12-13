import uuid
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session
from src.engine.domain_adapter import DomainConfig
from src.engine.strategies import BookingStrategy, get_strategy
from src.data.models import Booking


class BookingEngine:
    def __init__(self, config: DomainConfig):
        self.config = config
        self.strategy: BookingStrategy = get_strategy(config)

    def reserve(
        self,
        session: Session,
        resource_id: str,
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        quantity: int = 1,
        idempotency_key: Optional[str] = None,
    ) -> Booking:
        return self.strategy.reserve(
            session=session,
            resource_id=resource_id,
            user_id=user_id,
            extra_data=extra_data,
            quantity=quantity,
            idempotency_key=idempotency_key,
        )

    def reserve_batch(
        self,
        session: Session,
        resource_ids: List[str],
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> List[Booking]:
        return self.strategy.reserve_batch(
            session=session,
            resource_ids=resource_ids,
            user_id=user_id,
            extra_data=extra_data,
            idempotency_key=idempotency_key,
        )

    def commit(
        self, session: Session, booking_id: uuid.UUID, booking: Optional[Booking] = None
    ) -> Booking:
        """
        Commit a booking. If `booking` is provided, use it directly
        (avoiding a second DB fetch). Otherwise fetch it.
        """
        return self.strategy.commit(session=session, booking_id=booking_id, booking=booking)

    def cancel(
        self, session: Session, booking_id: uuid.UUID, booking: Optional[Booking] = None
    ) -> Booking:
        """
        Cancel a booking. If `booking` is provided, use it directly.
        """
        return self.strategy.cancel(session=session, booking_id=booking_id, booking=booking)

    def reschedule(
        self,
        session: Session,
        booking_id: uuid.UUID,
        new_resource_id: str,
        provider: Optional[str] = None,
        extra_data: Optional[Dict[str, Any]] = None,
    ) -> Booking:
        return self.strategy.reschedule(
            session=session,
            booking_id=booking_id,
            new_resource_id=new_resource_id,
            provider=provider,
            extra_data=extra_data,
        )

    def get_availability(self, session: Session, **filters: Any) -> Dict[str, Any]:
        return self.strategy.get_availability(session=session, **filters)

    def expire_stale_holds(self, session: Session) -> int:
        return self.strategy.expire_stale_holds(session=session)
