import pytest
import uuid
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from src.data.models import Base
from src.engine.config_loader import load_domain_config
from src.engine.booking_engine import BookingEngine

@pytest.fixture(scope="session")
def db_engine():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    yield engine

@pytest.fixture
def session(db_engine):
    SessionLocal = sessionmaker(bind=db_engine)
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()

CONFIG_DIR = Path("config/domains")
DOMAINS = [
    ("seat_booking", "A-123", "B-456", 1),
    ("slot_booking", "2023-12-01T10:00", "2023-12-01T11:00", 1),
    ("capacity_booking", "VIP_AREA_1", "VIP_AREA_2", 52), # 50 + 5% overbooking = 52
    ("standing_event", "VIP", "GENERAL", 1000)
]

@pytest.mark.parametrize("domain_name, valid_res1, valid_res2, eff_capacity", DOMAINS)
def test_engine_generic(session, domain_name, valid_res1, valid_res2, eff_capacity):
    config = load_domain_config(CONFIG_DIR / f"{domain_name}.yaml")
    engine = BookingEngine(config)
    
    # 1. Invalid regex check
    with pytest.raises(ValueError, match="Invalid resource_id format"):
        engine.reserve(session, "INVALID!!!", "user_1")
        
    # 2. Reserve one unit
    booking1 = engine.reserve(session, valid_res1, "user_1")
    assert booking1.status == 'pending'
    
    # 3. Commit the booking
    booking1 = engine.commit(session, booking1.id)
    assert booking1.status == 'confirmed'
    
    # 4. Fill remaining capacity (booking1 already confirmed occupies 1 slot)
    bookings = []
    for i in range(1, eff_capacity):
        b = engine.reserve(session, valid_res1, f"fill_user_{i}")
        bookings.append(b)
        
    # 5. Over capacity check
    with pytest.raises(ValueError, match="Capacity limit reached"):
        engine.reserve(session, valid_res1, "user_overflow")
        
    from typing import cast
    
    # 6. Cancel behavior
    b_to_cancel = engine.reserve(session, valid_res2, "user_cancel_test")
    if config.cancellation_rule == 'strict_no_refunds':
        engine.commit(session, cast(uuid.UUID, b_to_cancel.id))
        with pytest.raises(ValueError, match="Cancellations are not allowed"):
            engine.cancel(session, cast(uuid.UUID, b_to_cancel.id))
    else:
        engine.commit(session, cast(uuid.UUID, b_to_cancel.id))
        cancelled = engine.cancel(session, cast(uuid.UUID, b_to_cancel.id))
        assert cancelled.status == 'cancelled'
