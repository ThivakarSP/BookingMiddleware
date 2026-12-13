import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from sqlalchemy import String, Integer, Float, Boolean, DateTime, JSON, ForeignKey, Uuid, UniqueConstraint, text
from sqlalchemy.orm import declarative_base, Mapped, mapped_column, relationship, validates
from sqlalchemy.sql import func

Base = declarative_base()

def ensure_tzaware(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensure a datetime is timezone-aware (UTC). If naive, assume UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

class Booking(Base):
    __tablename__ = 'bookings'
    
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    domain: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    resource_id: Mapped[str] = mapped_column(String(100), nullable=False)
    user_id: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    hold_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    extra_data: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    quantity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)

    @validates('hold_expires_at', 'created_at', 'updated_at')
    def validate_datetime(self, key, value):
        """Automatically fix naive datetimes on read from DB."""
        return ensure_tzaware(value)

class RateLimitState(Base):
    __tablename__ = 'rate_limit_states'
    __table_args__ = (
        UniqueConstraint('scope', 'scope_key', name='uq_scope_scope_key'),
    )
    
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scope: Mapped[str] = mapped_column(String(50), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    current_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    current_usage: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class FraudScore(Base):
    __tablename__ = 'fraud_scores'
    
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    booking_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey('bookings.id'), nullable=True, index=True)
    pre_filter_result: Mapped[str] = mapped_column(String(50), nullable=False)
    ml_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    scoring_stage: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    ml_details: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    llm_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    llm_reasoning: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    scored_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    
    booking = relationship("Booking")

class LegacyFraudBookingReference(Base):
    __tablename__ = "legacy_fraud_booking_references"

    fraud_score_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fraud_scores.id"), primary_key=True)
    original_booking_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)


class AnomalyAlert(Base):
    __tablename__ = 'anomaly_alerts'
    
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    scope: Mapped[str] = mapped_column(String(100), nullable=False)
    anomaly_type: Mapped[str] = mapped_column(String(100), nullable=False)
    severity: Mapped[str] = mapped_column(String(50), nullable=False)
    details: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)


class User(Base):
    __tablename__ = 'users'

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default='customer')
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @validates('created_at')
    def validate_datetime(self, key, value):
        return ensure_tzaware(value)


class Payment(Base):
    __tablename__ = 'payments'

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('bookings.id'), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default='USD')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='pending')
    provider_ref: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    booking = relationship("Booking")

    @validates('created_at')
    def validate_datetime(self, key, value):
        return ensure_tzaware(value)


class AuditLog(Base):
    __tablename__ = 'audit_logs'

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    actor_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    details: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @validates('created_at')
    def validate_datetime(self, key, value):
        return ensure_tzaware(value)


def ensure_schema_updates(engine) -> None:
    """Safely add new columns to existing SQLite bookings table if missing."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as conn:
        fraud_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(fraud_scores)"))}
        for name, kind in (("ml_score", "FLOAT"), ("scoring_stage", "VARCHAR(32)"), ("ml_details", "JSON")):
            if fraud_cols and name not in fraud_cols:
                conn.execute(text(f"ALTER TABLE fraud_scores ADD COLUMN {name} {kind}"))
        rows = conn.execute(text("PRAGMA table_info(bookings)")).fetchall()
        if not rows:
            return
        existing_cols = {row[1] for row in rows}
        if "quantity" not in existing_cols:
            conn.execute(text("ALTER TABLE bookings ADD COLUMN quantity INTEGER DEFAULT 1"))
        if "idempotency_key" not in existing_cols:
            conn.execute(text("ALTER TABLE bookings ADD COLUMN idempotency_key VARCHAR(128)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_bookings_idempotency_key ON bookings (idempotency_key)"))
