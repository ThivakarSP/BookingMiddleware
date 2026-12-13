from datetime import datetime, timedelta, timezone
from pathlib import Path
import asyncio
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from src.data.models import (
    AuditLog,
    Base,
    Booking,
    Payment,
    User,
    ensure_schema_updates,
)
from src.engine.booking_engine import BookingEngine
from src.engine.config_loader import load_domain_config
from src.engine.domain_adapter import DomainConfig
from src.fraud_scoring.llm_scorer import GeminiFraudScorer

CONFIG_DIR = Path("config/domains")


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def test_ensure_schema_updates_and_new_models():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE bookings (
                    id CHAR(32) PRIMARY KEY,
                    domain VARCHAR(50) NOT NULL,
                    resource_id VARCHAR(100) NOT NULL,
                    user_id VARCHAR(100) NOT NULL,
                    status VARCHAR(50) NOT NULL,
                    hold_expires_at DATETIME,
                    created_at DATETIME,
                    updated_at DATETIME,
                    extra_data JSON
                )
                """
            )
        )
    ensure_schema_updates(engine)
    ensure_schema_updates(engine)  # idempotent

    with engine.connect() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(bookings)")).fetchall()}
    assert "quantity" in cols
    assert "idempotency_key" in cols

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    try:
        user = User(
            email="test@example.com",
            name="Test User",
            password_hash="hashed",
            role="customer",
        )
        booking = Booking(
            domain="seat_booking",
            resource_id="A-1",
            user_id="test@example.com",
            status="pending",
            quantity=1,
            idempotency_key="idem-1",
        )
        db.add_all([user, booking])
        db.flush()

        payment = Payment(
            booking_id=booking.id,
            user_id=str(user.id),
            amount=150.0,
            currency="USD",
            status="verified",
            provider_ref="pay_123",
        )
        audit = AuditLog(
            actor_id=str(user.id),
            actor_role="customer",
            action="payment.verified",
            target_type="booking",
            target_id=str(booking.id),
            details={"amount": 150.0},
        )
        db.add_all([payment, audit])
        db.commit()
        assert db.query(User).count() == 1
        assert db.query(Payment).count() == 1
        assert db.query(AuditLog).count() == 1
    finally:
        db.close()


def test_domain_config_auto_infers_booking_type():
    assert (
        DomainConfig(
            domain_name="d1",
            unit_type="seat",
            hold_duration_secs=60,
            cancellation_rule="allowed",
            capacity_mode="strict",
            resource_id_regex=".*",
        ).booking_type
        == "seat_based"
    )
    assert (
        DomainConfig(
            domain_name="d2",
            unit_type="time_slot",
            hold_duration_secs=60,
            cancellation_rule="allowed",
            capacity_mode="strict",
            resource_id_regex=".*",
        ).booking_type
        == "slot_based"
    )
    assert (
        DomainConfig(
            domain_name="d3",
            unit_type="room",
            hold_duration_secs=60,
            cancellation_rule="allowed",
            capacity_mode="strict",
            resource_id_regex=".*",
        ).booking_type
        == "resource_based"
    )


def test_seat_batch_and_availability(session):
    config = load_domain_config(CONFIG_DIR / "seat_booking.yaml")
    engine = BookingEngine(config)

    batch = engine.reserve_batch(session, ["A-1", "A-2"], "seat_u1", idempotency_key="batch-1")
    assert len(batch) == 2
    engine.commit(session, batch[0].id, booking=batch[0])

    # Atomic failure if any seat is occupied
    with pytest.raises(ValueError, match="Capacity limit reached"):
        engine.reserve_batch(session, ["A-3", "A-2"], "seat_u2")

    avail = engine.get_availability(session)
    assert avail["summary"]["total"] == 96
    assert avail["summary"]["confirmed"] == 1
    assert avail["summary"]["locked"] == 1
    assert avail["summary"]["available"] == 94

    by_id = {item["resource_id"]: item for item in avail["items"]}
    assert by_id["A-1"]["status"] == "confirmed"
    assert by_id["A-2"]["status"] == "locked"
    assert by_id["A-3"]["status"] == "available"


def test_capacity_and_inventory_quantity_and_user_limit(session):
    cap_config = load_domain_config(CONFIG_DIR / "capacity_booking.yaml")
    cap_engine = BookingEngine(cap_config)

    # Legacy booking with quantity=None counts as 1
    legacy = Booking(
        domain="capacity_booking",
        resource_id="VIP_AREA_1",
        user_id="legacy_u",
        status="confirmed",
        quantity=None,
    )
    session.add(legacy)
    session.flush()

    b1 = cap_engine.reserve(session, "VIP_AREA_1", "cap_u1", extra_data={"quantity": 4})
    assert b1.quantity == 4

    avail = cap_engine.get_availability(session, resource_id="VIP_AREA_1")
    vip = avail["items"][0]
    assert vip["confirmed"] == 1
    assert vip["locked"] == 4
    assert vip["available"] == 52 - 5

    # Exceeds max_per_user (10)
    with pytest.raises(ValueError, match="Per-user limit"):
        cap_engine.reserve(session, "GENERAL_ADMIT_1", "cap_u1", quantity=7)

    inv_config = load_domain_config(CONFIG_DIR / "standing_event.yaml")
    inv_engine = BookingEngine(inv_config)
    b_inv = inv_engine.reserve(session, "VIP", "inv_u1", quantity=3)
    assert b_inv.quantity == 3
    inv_avail = inv_engine.get_availability(session, resource_id="VIP")
    assert inv_avail["items"][0]["locked"] == 3
    assert inv_avail["items"][0]["available"] == 997


def test_slot_reschedule_and_provider(session):
    config = load_domain_config(CONFIG_DIR / "slot_booking.yaml")
    engine = BookingEngine(config)

    b1 = engine.reserve(
        session, "2026-12-20T09:00", "slot_u1", extra_data={"provider": "dr_chen"}
    )
    engine.reserve(
        session, "2026-12-20T10:00", "slot_u2", extra_data={"provider": "alex_rivera"}
    )

    with pytest.raises(ValueError, match="Capacity limit reached"):
        engine.reschedule(session, b1.id, "2026-12-20T10:00", provider="alex_rivera")

    moved = engine.reschedule(session, b1.id, "2026-12-20T11:00", provider="sam_patel")
    assert moved.resource_id == "2026-12-20T11:00"
    assert moved.extra_data["provider"] == "sam_patel"

    avail = engine.get_availability(session, date="2026-12-20")
    by_id = {item["resource_id"]: item for item in avail["items"]}
    assert by_id["2026-12-20T09:00"]["status"] == "available"
    assert by_id["2026-12-20T11:00"]["status"] == "locked"
    assert by_id["2026-12-20T11:00"]["provider"] == "sam_patel"


def test_resource_date_range_overlap_and_expire_holds(session):
    config = load_domain_config(CONFIG_DIR / "hotel_booking.yaml")
    engine = BookingEngine(config)

    b1 = engine.reserve(
        session,
        "ROOM-101",
        "hotel_u1",
        extra_data={"start_date": "2026-12-10", "end_date": "2026-12-12"},
    )
    engine.commit(session, b1.id)

    # Overlapping range fails
    with pytest.raises(ValueError, match="not available for the selected date range"):
        engine.reserve(
            session,
            "ROOM-101",
            "hotel_u2",
            extra_data={"start_date": "2026-12-11", "end_date": "2026-12-13"},
        )

    # Adjacent non-overlapping checkout->checkin succeeds
    b2 = engine.reserve(
        session,
        "ROOM-101",
        "hotel_u2",
        extra_data={"start_date": "2026-12-12", "end_date": "2026-12-14"},
    )
    assert b2.status == "pending"

    avail = engine.get_availability(
        session, start_date="2026-12-10", end_date="2026-12-12"
    )
    by_id = {item["resource_id"]: item for item in avail["items"]}
    assert by_id["ROOM-101"]["status"] == "confirmed"
    assert by_id["ROOM-102"]["status"] == "available"
    assert by_id["ROOM-102"]["nights"] == 2

    # Expire stale holds frees ROOM-101 for 12-14
    b2.hold_expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    session.flush()
    expired_count = engine.expire_stale_holds(session)
    assert expired_count == 1
    b3 = engine.reserve(
        session,
        "ROOM-101",
        "hotel_u3",
        extra_data={"start_date": "2026-12-12", "end_date": "2026-12-14"},
    )
    assert b3.status == "pending"


def test_llm_scorer_sync_client_non_blocking():
    class SyncResponse:
        text = '{"risk_score": 0.42, "risk_factors": ["test_factor"]}'

    class SyncModels:
        def generate_content(self, **kwargs):
            return SyncResponse()

    class SyncClient:
        models = SyncModels()

    scorer = GeminiFraudScorer()
    scorer.client = SyncClient()
    score, factors = asyncio.run(scorer.evaluate_fraud_risk("seat_booking", "u1", {}))
    assert score == 0.42
    assert factors == ["test_factor"]
