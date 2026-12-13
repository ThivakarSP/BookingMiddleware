"""Exercise committed transactions using independent PostgreSQL backend processes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
import time
import uuid

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from sqlalchemy import create_engine

from src.data.database import DATABASE_URL, _normalize_db_url
from src.data.models import Booking, FraudScore
from src.engine import state_store
from src.engine.booking_engine import BookingEngine
from src.engine.config_loader import load_domain_config

pytestmark = pytest.mark.skipif(
    make_url(_normalize_db_url(DATABASE_URL)).get_backend_name() != "postgresql",
    reason="Requires PostgreSQL DATABASE_URL",
)


@pytest.fixture
def platform():
    engine = create_engine(_normalize_db_url(DATABASE_URL), poolclass=NullPool,
                           connect_args={"options": "-c lock_timeout=5000 -c statement_timeout=10000"})
    domains = []
    def domain(name, **settings):
        config = load_domain_config(f"config/domains/{name}.yaml").model_copy(deep=True)
        config.domain_name = f"{name}_{uuid.uuid4().hex[:20]}"
        for key, value in settings.items():
            setattr(config, key, value)
        domains.append(config.domain_name)
        return BookingEngine(config)
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "ca94e7f028ab"
            assert connection.get_isolation_level() == "READ COMMITTED"
        yield engine, domain
    finally:
        if domains:
            with engine.begin() as connection:
                ids = select(Booking.id).where(Booking.domain.in_(domains))
                connection.execute(delete(FraudScore).where(FraudScore.booking_id.in_(ids)))
                connection.execute(delete(Booking).where(Booking.domain.in_(domains)))
        engine.dispose()


def race(engine, attempts, operation, expected_error):
    barrier = Barrier(attempts, timeout=12)
    def worker(i):
        with Session(engine) as session:
            pid = session.scalar(text("SELECT pg_backend_pid()"))
            barrier.wait()
            try:
                result = operation(session, i)
                session.commit()
            except ValueError as error:
                session.rollback()
                assert expected_error in str(error)
                result = None
            return pid, result
    with ThreadPoolExecutor(attempts) as pool:
        outcomes = list(pool.map(worker, range(attempts)))
    assert len({pid for pid, _ in outcomes}) == attempts
    return [result for _, result in outcomes if result is not None]


@pytest.mark.parametrize("name,rid,quantity,limit,winners", [
    ("seat_booking", "A-1", 1, 1, 1),
    ("capacity_booking", "GENERAL_ADMIT_1", 2, 52, 5),
    ("standing_event", "VIP", 2, 1000, 5),
])
def test_resource_contention(platform, name, rid, quantity, limit, winners):
    engine, domain = platform
    service = domain(name)
    remaining = limit - quantity * winners
    with Session(engine) as session, session.begin():
        while remaining:
            qty = min(10, remaining)
            service.reserve(session, rid, str(uuid.uuid4()), quantity=qty)
            remaining -= qty
    results = race(engine, 8, lambda s, i: service.reserve(s, rid, str(i), quantity=quantity).id,
                   "Capacity limit")
    assert len(set(results)) == winners
    with Session(engine) as session:
        assert state_store.get_active_bookings_count(session, service.config.domain_name, rid) == limit


def test_hotel_overlap(platform):
    engine, domain = platform
    service = domain("hotel_booking")
    def reserve(session, i):
        return service.reserve(session, "ROOM-A", str(i), {
            "start_date": f"2035-01-0{1+i}", "end_date": f"2035-01-0{5+i}"}).id
    winners = race(engine, 2, reserve, "selected date range")
    assert len(winners) == 1
    with Session(engine) as s, s.begin():
        rows = state_store.get_active_bookings(s, service.config.domain_name)
        assert [b.id for b in rows] == winners
        service.reserve(s, "ROOM-A", "adjacent", {"start_date": rows[0].extra_data["end_date"], "end_date": "2035-01-10"})


def test_cross_resource_user_limit(platform):
    engine, domain = platform
    service = domain("seat_booking", max_per_user=1)
    assert len(race(engine, 6, lambda s, i: service.reserve(s, f"A-{i}", "same").id, "Per-user limit")) == 1


def test_reverse_batches(platform):
    engine, domain = platform
    service = domain("seat_booking")
    seats = ["A-1", "A-2"]
    result = race(engine, 2, lambda s, i: [b.id for b in service.reserve_batch(
        s, seats if i else seats[::-1], str(i))], "Capacity limit")
    assert len(result) == 1 and len(result[0]) == 2


@pytest.mark.parametrize("both_move", [False, True], ids=["reserve-versus-move", "two-moves"])
def test_slot_race(platform, both_move):
    engine, domain = platform
    service = domain("slot_booking")
    target = "2035-01-01T12:00"
    with Session(engine) as s, s.begin():
        ids = [service.reserve(s, f"2035-01-01T0{i}:00", str(i)).id for i in range(2)]
    def attempt(s, i):
        if i == 0 or both_move:
            return service.reschedule(s, ids[i], target).id
        return service.reserve(s, target, "third").id
    assert len(race(engine, 2, attempt, "Capacity limit")) == 1
    with Session(engine) as s:
        assert state_store.get_active_bookings_count(s, service.config.domain_name, target) == 1


def test_idempotent_replay(platform):
    engine, domain = platform
    service = domain("capacity_booking")
    ids = race(engine, 6, lambda s, i: service.reserve(s, "ZONE", "same", idempotency_key="key").id, "")
    assert len(ids) == 6 and len(set(ids)) == 1
    with Session(engine) as s:
        assert len(state_store.get_active_bookings(s, service.config.domain_name)) == 1


@pytest.mark.parametrize("zone", ["UTC", "Asia/Kolkata"])
def test_expiration(platform, zone):
    engine, domain = platform
    service = domain("seat_booking")
    with Session(engine) as s, s.begin():
        s.execute(text("SELECT set_config('TimeZone', :zone, true)"), {"zone": zone})
        old = service.reserve(s, "A-1", "first")
        old.hold_expires_at = datetime.now(timezone.utc) - timedelta(minutes=2)
        service.reserve(s, "A-2", "other")
        s.flush()
        assert service.expire_stale_holds(s) == 1
        service.reserve(s, "A-1", "second")


def test_uuid_round_trip(platform):
    engine, domain = platform
    service = domain("seat_booking")
    with Session(engine) as s, s.begin():
        bid = service.reserve(s, "A-1", "one").id
        s.add(FraudScore(booking_id=bid, pre_filter_result="pass"))
    with Session(engine) as s:
        assert isinstance(bid, uuid.UUID)
        assert state_store.get_booking_for_update(s, bid).id == bid
        assert s.scalar(select(FraudScore.booking_id).where(FraudScore.booking_id == bid)) == bid


def test_batch_failure(platform):
    engine, domain = platform
    service = domain("seat_booking")
    with Session(engine) as s, s.begin():
        service.reserve(s, "A-2", "one")
    with pytest.raises(ValueError, match="Capacity limit"), Session(engine) as s, s.begin():
        service.reserve_batch(s, ["A-1", "A-2"], "two")
    with Session(engine) as s:
        assert [b.resource_id for b in state_store.get_active_bookings(s, service.config.domain_name)] == ["A-2"]


@pytest.mark.parametrize("refresh", [False, True], ids=["rollback-releases-capacity", "row-refresh-after-wait"])
def test_blocked_transaction(platform, refresh):
    engine, domain = platform
    service = domain("seat_booking")
    with Session(engine) as holder, Session(engine) as observer, ThreadPoolExecutor(1) as pool:
        record = service.reserve(holder, "A-1", "one")
        bid = record.id
        if refresh:
            holder.commit()
            state_store.get_booking_for_update(holder, bid).status = "confirmed"
        holder_pid = holder.scalar(text("SELECT pg_backend_pid()"))
        def waiter():
            with Session(engine) as s, s.begin():
                if refresh:
                    original = s.get(Booking, bid)
                    assert original.status == "pending"
                    return state_store.get_booking_for_update(s, bid).status
                assert s.get(Booking, bid) is None
                return service.reserve(s, "A-1", "two").id
        future = pool.submit(waiter)
        deadline = time.monotonic() + 4
        try:
            while not observer.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE :pid = ANY(pg_blocking_pids(pid)))"), {"pid": holder_pid}):
                assert time.monotonic() < deadline, "Waiter never blocked on holder"
                observer.rollback()
                time.sleep(0.02)
        finally:
            if refresh:
                holder.commit()
            else:
                holder.rollback()
        result = future.result(timeout=6)
        if refresh:
            assert result == "confirmed"
        else:
            assert result != bid and observer.get(Booking, bid) is None
            assert observer.get(Booking, result) is not None

