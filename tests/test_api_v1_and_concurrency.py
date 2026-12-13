from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from src.concurrency_controller.signal_collector import accumulator
from src.data.models import Base, Booking, ensure_schema_updates
from src.engine.booking_engine import BookingEngine
from src.gateway.api import ENGINES, app
from src.gateway.auth import get_db, seed_default_users, set_session_factory


@pytest.fixture(autouse=True)
def reset_metrics_accumulator():
    """Keep global MetricsAccumulator clean so test_concurrency_controller passes in full suite."""
    accumulator.extract_and_reset()
    yield
    accumulator.extract_and_reset()


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch):
    """Provide a FastAPI TestClient backed by an isolated temporary SQLite DB."""
    db_path = tmp_path / "test_gateway_v1.db"
    test_engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(test_engine, "connect")
    def _set_pragma(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    Base.metadata.create_all(bind=test_engine)
    ensure_schema_updates(test_engine)
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    seed_db = TestSessionLocal()
    try:
        seed_default_users(seed_db)
    finally:
        seed_db.close()

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    async def _noop_enqueue(*_args, **_kwargs):
        return f"mock-msg-{uuid.uuid4().hex[:8]}"

    # Isolate DB and bypass external Redis/RabbitMQ side effects for deterministic tests
    monkeypatch.setattr("src.gateway.routers_v1.rate_limiter", lambda *a, **kw: None)
    monkeypatch.setattr("src.gateway.routers_v1.queue_client_instance.async_enqueue", _noop_enqueue)

    prev_factory = app.state.session_local
    prev_engines = dict(app.state.engines)
    set_session_factory(TestSessionLocal)
    app.state.session_local = TestSessionLocal
    app.dependency_overrides[get_db] = override_get_db

    try:
        # Use TestClient without entering lifespan so background workers don't touch booking.db
        client = TestClient(app)
        yield client, TestSessionLocal
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.state.session_local = prev_factory
        app.state.engines = prev_engines
        set_session_factory(prev_factory)
        test_engine.dispose()


def _login(client: TestClient, email: str, password: str, admin: bool = False) -> str:
    url = "/api/v1/admin/auth/login" if admin else "/api/v1/auth/login"
    resp = client.post(url, json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_auth_and_admin_rbac(isolated_client):
    client, _ = isolated_client

    # Register a fresh customer
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "new.customer@example.com",
            "name": "New Customer",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201, reg.text
    cust_token = reg.json()["access_token"]
    assert reg.json()["user"]["role"] == "customer"

    # Duplicate email returns 409
    dup = client.post(
        "/api/v1/auth/register",
        json={
            "email": "new.customer@example.com",
            "name": "New Customer",
            "password": "Password123!",
        },
    )
    assert dup.status_code == 409

    # Customer login works
    logged_token = _login(client, "new.customer@example.com", "Password123!", admin=False)
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {logged_token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "new.customer@example.com"

    # Customer rejected on admin login and admin endpoints
    cust_admin = client.post(
        "/api/v1/admin/auth/login",
        json={"email": "new.customer@example.com", "password": "Password123!"},
    )
    assert cust_admin.status_code == 403

    assert client.get("/api/v1/admin/dashboard/overview").status_code == 401
    assert (
        client.get(
            "/api/v1/admin/dashboard/overview",
            headers={"Authorization": f"Bearer {cust_token}"},
        ).status_code
        == 403
    )

    # Seeded admin login succeeds and can access admin routes
    admin_token = _login(client, "admin@adaptivebooking.io", "Admin@1234", admin=True)
    ov = client.get(
        "/api/v1/admin/dashboard/overview",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert ov.status_code == 200, ov.text
    assert "stats" in ov.json()


def test_all_five_strategies_e2e_flow(isolated_client):
    client, _ = isolated_client
    token = _login(client, "customer@adaptivebooking.io", "Customer@1234")
    headers = {"Authorization": f"Bearer {token}"}

    # Discovery
    dom_res = client.get("/api/v1/domains")
    assert dom_res.status_code == 200
    names = {d["domain_name"] for d in dom_res.json()["domains"]}
    assert {"seat_booking", "capacity_booking", "slot_booking", "standing_event", "hotel_booking"}.issubset(names)

    for domain in ["seat_booking", "capacity_booking", "slot_booking", "standing_event", "hotel_booking"]:
        av = client.get(f"/api/v1/availability/{domain}")
        assert av.status_code == 200, f"{domain}: {av.text}"
        assert "summary" in av.json() and "items" in av.json()

    # 1. seat_based (multi-seat batch reserve -> pay -> strict_no_refunds blocks cancel after confirm)
    seat_res = client.post(
        "/api/v1/bookings",
        json={"domain": "seat_booking", "resource_ids": ["C-5", "C-6"]},
        headers=headers,
    )
    assert seat_res.status_code == 200, seat_res.text
    seat_ids = [b["booking_id"] for b in seat_res.json()["bookings"]]
    assert len(seat_ids) == 2

    pay_seat = client.post(
        f"/api/v1/bookings/{seat_ids[0]}/pay",
        json={"payment_method": "card", "card_last4": "4242"},
        headers=headers,
    )
    assert pay_seat.status_code == 200, pay_seat.text
    assert pay_seat.json()["status"] == "confirmed"
    assert pay_seat.json()["payment"]["status"] == "verified"

    # Second seat is still pending -> cancelling pending seat succeeds
    cancel_pending_seat = client.post(f"/api/v1/bookings/{seat_ids[1]}/cancel", headers=headers)
    assert cancel_pending_seat.status_code == 200
    assert cancel_pending_seat.json()["status"] == "cancelled"

    # 2. capacity_based (quantity=3 -> pay -> cancel with refund)
    cap_res = client.post(
        "/api/v1/bookings",
        json={"domain": "capacity_booking", "resource_id": "VIP_AREA_1", "quantity": 3},
        headers=headers,
    )
    assert cap_res.status_code == 200, cap_res.text
    cap_id = cap_res.json()["booking_id"]
    assert cap_res.json()["quantity"] == 3

    assert client.post(f"/api/v1/bookings/{cap_id}/pay", json={}, headers=headers).status_code == 200
    cap_cancel = client.post(f"/api/v1/bookings/{cap_id}/cancel", headers=headers)
    assert cap_cancel.status_code == 200
    assert cap_cancel.json()["status"] == "cancelled"
    assert cap_cancel.json()["payment"]["status"] == "refunded"

    # 3. slot_based (reserve -> reschedule -> commit -> cancel)
    slot_res = client.post(
        "/api/v1/bookings",
        json={"domain": "slot_booking", "resource_id": "2026-12-22T09:00", "provider": "dr_chen"},
        headers=headers,
    )
    assert slot_res.status_code == 200, slot_res.text
    slot_id = slot_res.json()["booking_id"]

    resch = client.post(
        f"/api/v1/bookings/{slot_id}/reschedule",
        json={"new_resource_id": "2026-12-22T10:30", "provider": "sam_patel"},
        headers=headers,
    )
    assert resch.status_code == 200, resch.text
    assert resch.json()["resource_id"] == "2026-12-22T10:30"
    assert resch.json()["extra_data"]["provider"] == "sam_patel"

    assert client.post(f"/api/v1/bookings/{slot_id}/commit", headers=headers).json()["status"] == "confirmed"
    assert client.post(f"/api/v1/bookings/{slot_id}/cancel", headers=headers).json()["status"] == "cancelled"

    # 4. resource_based (hotel_booking date range + overlap rejection + commit)
    hotel_res = client.post(
        "/api/v1/bookings",
        json={
            "domain": "hotel_booking",
            "resource_id": "ROOM-101",
            "start_date": "2026-12-24",
            "end_date": "2026-12-27",
        },
        headers=headers,
    )
    assert hotel_res.status_code == 200, hotel_res.text
    assert hotel_res.json()["amount"] == 540.0  # 3 nights * $180
    hotel_overlap = client.post(
        "/api/v1/bookings",
        json={
            "domain": "hotel_booking",
            "resource_id": "ROOM-101",
            "start_date": "2026-12-25",
            "end_date": "2026-12-28",
        },
        headers=headers,
    )
    assert hotel_overlap.status_code == 400

    # 5. inventory_based (standing_event quantity=2 -> pay)
    inv_res = client.post(
        "/api/v1/bookings",
        json={"domain": "standing_event", "resource_id": "EARLYBIRD", "quantity": 2},
        headers=headers,
    )
    assert inv_res.status_code == 200, inv_res.text
    inv_id = inv_res.json()["booking_id"]
    assert client.post(f"/api/v1/bookings/{inv_id}/pay", json={}, headers=headers).json()["status"] == "confirmed"

    # Customer booking history includes all created bookings
    hist = client.get("/api/v1/users/bookings", headers=headers)
    assert hist.status_code == 200
    assert hist.json()["total"] >= 5


def test_idempotency_key_replay_safety(isolated_client):
    client, SessionLocal = isolated_client
    token = _login(client, "customer@adaptivebooking.io", "Customer@1234")
    idem_key = f"idem-{uuid.uuid4()}"
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": idem_key}

    first = client.post(
        "/api/v1/bookings",
        json={"domain": "capacity_booking", "resource_id": "GENERAL_ADMIT_1", "quantity": 4},
        headers=headers,
    )
    assert first.status_code == 200, first.text

    second = client.post(
        "/api/v1/bookings",
        json={"domain": "capacity_booking", "resource_id": "GENERAL_ADMIT_1", "quantity": 4},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["booking_id"] == first.json()["booking_id"]

    db = SessionLocal()
    try:
        rows = db.query(Booking).filter(Booking.idempotency_key == idem_key).all()
        assert len(rows) == 1
    finally:
        db.close()


def test_concurrent_seat_reservation_only_one_succeeds(isolated_client):
    client, SessionLocal = isolated_client
    threads = 8
    barrier = threading.Barrier(threads)

    def attempt(idx: int):
        barrier.wait()
        return client.post(
            "/api/v1/bookings",
            json={"domain": "seat_booking", "resource_id": "E-9"},
            headers={"X-User-Id": f"concurrent_seat_user_{idx}"},
        )

    with ThreadPoolExecutor(max_workers=threads) as pool:
        responses = list(pool.map(attempt, range(threads)))

    ok = [r for r in responses if r.status_code == 200]
    rejected = [r for r in responses if r.status_code == 400]
    assert len(ok) == 1, f"Expected exactly 1 success, got {[r.status_code for r in responses]}"
    assert len(rejected) == threads - 1

    db = SessionLocal()
    try:
        rows = (
            db.query(Booking)
            .filter(Booking.domain == "seat_booking", Booking.resource_id == "E-9")
            .all()
        )
        assert len(rows) == 1
    finally:
        db.close()


def test_concurrent_capacity_and_inventory_never_exceed_max_allowed(isolated_client):
    client, SessionLocal = isolated_client

    # capacity_booking VIP_AREA_1 has max_capacity=50 + 5% overbooking = 52 max_allowed
    cap_threads = 8
    cap_barrier = threading.Barrier(cap_threads)

    def attempt_capacity(idx: int):
        cap_barrier.wait()
        return client.post(
            "/api/v1/bookings",
            json={"domain": "capacity_booking", "resource_id": "VIP_AREA_1", "quantity": 8},
            headers={"X-User-Id": f"cap_conc_user_{idx}"},
        )

    with ThreadPoolExecutor(max_workers=cap_threads) as pool:
        cap_responses = list(pool.map(attempt_capacity, range(cap_threads)))

    cap_ok = [r for r in cap_responses if r.status_code == 200]
    cap_rejected = [r for r in cap_responses if r.status_code == 400]
    assert len(cap_ok) <= 6  # 6 * 8 = 48 <= 52 < 7 * 8 = 56
    assert len(cap_ok) >= 1
    assert len(cap_ok) + len(cap_rejected) == cap_threads

    db = SessionLocal()
    try:
        cap_rows = (
            db.query(Booking)
            .filter(Booking.domain == "capacity_booking", Booking.resource_id == "VIP_AREA_1")
            .all()
        )
        total_cap_qty = sum(r.quantity or 1 for r in cap_rows)
        assert total_cap_qty <= 52
    finally:
        db.close()

    # standing_event with temporary smaller stock (15) to verify inventory concurrency under contention
    orig_cfg = ENGINES["standing_event"].config
    small_inv_cfg = orig_cfg.model_copy(
        update={
            "max_capacity": 15,
            "inventory_items": [
                {**(item), "total_stock": 15} if item.get("id") == "EARLYBIRD" else item
                for item in (orig_cfg.inventory_items or [])
            ],
        }
    )
    app.state.engines = {**app.state.engines, "standing_event": BookingEngine(small_inv_cfg)}

    inv_threads = 6
    inv_barrier = threading.Barrier(inv_threads)

    def attempt_inventory(idx: int):
        inv_barrier.wait()
        return client.post(
            "/api/v1/bookings",
            json={"domain": "standing_event", "resource_id": "EARLYBIRD", "quantity": 5},
            headers={"X-User-Id": f"inv_conc_user_{idx}"},
        )

    with ThreadPoolExecutor(max_workers=inv_threads) as pool:
        inv_responses = list(pool.map(attempt_inventory, range(inv_threads)))

    inv_ok = [r for r in inv_responses if r.status_code == 200]
    inv_rejected = [r for r in inv_responses if r.status_code == 400]
    assert len(inv_ok) <= 3  # 3 * 5 = 15 <= 15
    assert len(inv_ok) >= 1
    assert len(inv_ok) + len(inv_rejected) == inv_threads

    db = SessionLocal()
    try:
        inv_rows = (
            db.query(Booking)
            .filter(Booking.domain == "standing_event", Booking.resource_id == "EARLYBIRD")
            .all()
        )
        total_inv_qty = sum(r.quantity or 1 for r in inv_rows)
        assert total_inv_qty <= 15
    finally:
        db.close()
