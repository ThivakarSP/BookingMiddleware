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
from src.gateway.auth import (
    create_access_token,
    get_db,
    seed_default_users,
    set_session_factory,
    validate_jwt_configuration,
)
from src.gateway.middleware import _get_redis, reset_auth_rate_limits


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
    reset_auth_rate_limits()
    try:
        r = _get_redis()
        for k in r.keys("rl:auth:*"):
            r.delete(k)
    except Exception:
        pass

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


def test_legacy_admin_endpoints_require_admin_auth(isolated_client):
    client, _ = isolated_client
    cust_token = _login(client, "customer@adaptivebooking.io", "Customer@1234", admin=False)
    admin_token = _login(client, "admin@adaptivebooking.io", "Admin@1234", admin=True)

    legacy_paths = [
        "/admin/stats",
        "/admin/rate-limits",
        "/admin/fraud-scores",
        "/admin/anomaly-alerts",
        "/admin/queue-status",
        "/admin/bookings",
    ]
    for path in legacy_paths:
        assert client.get(path).status_code == 401, f"Expected 401 unauth on {path}"
        assert (
            client.get(path, headers={"Authorization": f"Bearer {cust_token}"}).status_code == 403
        ), f"Expected 403 customer on {path}"
        resp = client.get(path, headers={"Authorization": f"Bearer {admin_token}"})
        assert resp.status_code == 200, f"Expected 200 admin on {path}, got {resp.status_code}: {resp.text}"


def test_admin_sse_single_use_ticket_and_rejects_jwt_in_url(isolated_client, monkeypatch):
    import asyncio

    client, _ = isolated_client
    cust_token = _login(client, "customer@adaptivebooking.io", "Customer@1234", admin=False)
    admin_token = _login(client, "admin@adaptivebooking.io", "Admin@1234", admin=True)

    # Ticket issuance requires admin
    assert client.post("/api/v1/admin/stream-ticket").status_code == 401
    assert (
        client.post(
            "/api/v1/admin/stream-ticket",
            headers={"Authorization": f"Bearer {cust_token}"},
        ).status_code
        == 403
    )

    ticket_resp = client.post(
        "/api/v1/admin/stream-ticket",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert ticket_resp.status_code == 200, ticket_resp.text
    ticket = ticket_resp.json()["ticket"]
    assert ticket_resp.json()["expires_in"] == 60

    # JWT passed in ?token= URL query param must be rejected
    assert client.get(f"/api/v1/admin/stream?token={admin_token}").status_code == 401
    assert client.get("/api/v1/admin/stream").status_code == 401

    # End the infinite SSE stream cleanly after the first emitted telemetry event
    async def _stop_after_first_event(_seconds: float):
        raise asyncio.CancelledError()

    monkeypatch.setattr("src.gateway.routers_v1.asyncio.sleep", _stop_after_first_event)

    sse_resp = client.get(f"/api/v1/admin/stream?ticket={ticket}")
    assert sse_resp.status_code == 200
    assert "text/event-stream" in sse_resp.headers.get("content-type", "")
    assert sse_resp.text.startswith("data:")

    # Reusing the same ticket is rejected (single-use)
    assert client.get(f"/api/v1/admin/stream?ticket={ticket}").status_code == 401


def test_refresh_token_rotation_and_reuse_rejection(isolated_client):
    client, _ = isolated_client

    # Customer login issues both access_token and refresh_token
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "customer@adaptivebooking.io", "password": "Customer@1234"},
    )
    assert login_resp.status_code == 200
    body = login_resp.json()
    refresh_1 = body["refresh_token"]
    assert refresh_1

    # Refresh token cannot be used as Bearer access token
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh_1}"}).status_code
        == 401
    )

    # Customer refresh token cannot be used on admin refresh
    assert (
        client.post("/api/v1/admin/auth/refresh", json={"refresh_token": refresh_1}).status_code
        == 403
    )

    # Refresh rotates tokens (re-login first because admin refresh consumed refresh_1's jti!)
    login_resp_2 = client.post(
        "/api/v1/auth/login",
        json={"email": "customer@adaptivebooking.io", "password": "Customer@1234"},
    )
    refresh_a = login_resp_2.json()["refresh_token"]

    rot = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_a})
    assert rot.status_code == 200, rot.text
    refresh_b = rot.json()["refresh_token"]
    assert refresh_b and refresh_b != refresh_a
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {rot.json()['access_token']}"},
        ).status_code
        == 200
    )

    # Reusing rotated refresh_a must fail with 401
    reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_a})
    assert reuse.status_code == 401

    # Admin refresh token rotation works & rejects reuse
    admin_login = client.post(
        "/api/v1/admin/auth/login",
        json={"email": "admin@adaptivebooking.io", "password": "Admin@1234"},
    )
    assert admin_login.status_code == 200
    adm_ref_1 = admin_login.json()["refresh_token"]
    adm_rot = client.post("/api/v1/admin/auth/refresh", json={"refresh_token": adm_ref_1})
    assert adm_rot.status_code == 200, adm_rot.text
    assert adm_rot.json()["refresh_token"] != adm_ref_1
    assert (
        client.post("/api/v1/admin/auth/refresh", json={"refresh_token": adm_ref_1}).status_code
        == 401
    )


def test_auth_endpoints_rate_limited(isolated_client):
    client, _ = isolated_client
    for i in range(20):
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "customer@adaptivebooking.io", "password": "wrong-password"},
        )
        assert resp.status_code == 401, f"Attempt {i + 1} returned {resp.status_code}"

    throttled = client.post(
        "/api/v1/auth/login",
        json={"email": "customer@adaptivebooking.io", "password": "wrong-password"},
    )
    assert throttled.status_code == 429


def test_production_jwt_secret_guard(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        validate_jwt_configuration()

    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_access_token({"sub": "user-1"})

    monkeypatch.setenv("JWT_SECRET", "dev-insecure-booking-middleware-secret-change-in-prod")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        validate_jwt_configuration()

    monkeypatch.setenv("JWT_SECRET", "prod-strong-secret-key-987654321")
    assert validate_jwt_configuration() == "prod-strong-secret-key-987654321"
    token = create_access_token({"sub": "user-1"})
    assert token.count(".") == 2


def test_create_db_engine_sqlite_and_postgres_config(tmp_path: Path, monkeypatch):
    from src.data import database

    sqlite_url = f"sqlite:///{tmp_path / 'db_cfg_test.db'}"
    eng = database.create_db_engine(sqlite_url)
    try:
        assert database.is_sqlite(eng) is True
        assert database.is_sqlite(sqlite_url) is True
        with eng.connect() as conn:
            mode = conn.exec_driver_sql("PRAGMA journal_mode").scalar()
            assert str(mode).lower() == "wal"
    finally:
        eng.dispose()

    captured = {}

    def _fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return "FAKE_PG_ENGINE"

    monkeypatch.setattr(database, "create_engine", _fake_create_engine)
    pg_url = "postgres://user:pass@localhost:5432/bookings"
    assert database.is_sqlite(pg_url) is False
    pg_eng = database.create_db_engine(pg_url)
    assert pg_eng == "FAKE_PG_ENGINE"
    assert captured["url"].startswith("postgresql")
    assert captured["kwargs"].get("pool_pre_ping") is True


def test_alembic_upgrade_head_on_fresh_sqlite_db(tmp_path: Path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect
    import os

    db_file = tmp_path / "alembic_fresh.db"
    db_url = f"sqlite:///{db_file}"

    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url
    try:
        cfg = Config("alembic.ini")
        command.upgrade(cfg, "head")
    finally:
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url

    check_eng = create_engine(db_url)
    try:
        inspector = inspect(check_eng)
        tables = set(inspector.get_table_names())
        expected_tables = {
            "bookings",
            "rate_limit_states",
            "fraud_scores",
            "anomaly_alerts",
            "users",
            "payments",
            "audit_logs",
            "alembic_version",
        }
        assert expected_tables.issubset(tables)
        booking_cols = {col["name"] for col in inspector.get_columns("bookings")}
        assert {"quantity", "idempotency_key"}.issubset(booking_cols)
    finally:
        check_eng.dispose()


def test_acquire_resource_xact_lock_postgresql():
    from types import SimpleNamespace
    from src.engine.state_store import acquire_resource_xact_lock

    executed = []

    class _FakeSession:
        bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        def execute(self, stmt, params=None):
            executed.append((str(stmt), params))

    acquire_resource_xact_lock(_FakeSession(), "seat_booking", "A-1")
    assert len(executed) == 1
    assert "pg_advisory_xact_lock" in executed[0][0]
    assert executed[0][1] == {"lock_key": "seat_booking:A-1"}


def test_system_health_reports_standalone_worker_heartbeat(isolated_client, monkeypatch):
    import json
    import time

    client, _ = isolated_client
    admin_token = _login(client, "admin@adaptivebooking.io", "Admin@1234", admin=True)

    hb_payload = json.dumps({"pid": 4242, "ts": time.time(), "worker_count": 3})

    class _FakeRedis:
        def ping(self):
            return True

        def get(self, key):
            return hb_payload if key == "worker:heartbeat" else None

    monkeypatch.setenv("EMBEDDED_WORKERS", "false")
    monkeypatch.setattr("src.gateway.routers_v1._get_redis", lambda: _FakeRedis())

    resp = client.get(
        "/api/v1/admin/system/health",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["database"]["dialect"] == "sqlite"
    assert body["services"]["database"]["dialect"] == "sqlite"
    assert body["workers"]["mode"] == "standalone"
    assert body["workers"]["heartbeat_present"] is True
    assert body["workers"]["heartbeat"]["pid"] == 4242
    assert body["workers"]["standalone_worker"]["status"] == "running"


def test_payment_intent_and_hmac_webhook_verification(isolated_client, monkeypatch):
    import hashlib
    import hmac
    import json

    monkeypatch.setenv("PAYMENT_WEBHOOK_SECRET", "test-webhook-secret-xyz")
    client, SessionLocal = isolated_client
    cust_token = _login(client, "customer@adaptivebooking.io", "Customer@1234", admin=False)
    headers = {"Authorization": f"Bearer {cust_token}"}

    # Reserve a booking requiring payment
    res = client.post(
        "/api/v1/bookings",
        json={"domain": "seat_booking", "resource_id": "A-8"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    booking_id = res.json()["booking_id"]

    # Create payment intent
    pi_resp = client.post(
        f"/api/v1/bookings/{booking_id}/payment-intent",
        json={"payment_method": "card", "currency": "USD"},
        headers=headers,
    )
    assert pi_resp.status_code == 200, pi_resp.text
    pi = pi_resp.json()
    assert pi["status"] == "pending"
    assert pi["amount"] == 150.0  # VIP Front row A
    assert pi["provider_ref"].startswith("pi_")
    expected_canonical_sig = hmac.new(
        b"test-webhook-secret-xyz",
        f"{booking_id}:{pi['provider_ref']}:{pi['amount']:.2f}:USD".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    assert pi["hmac_signature"] == expected_canonical_sig

    webhook_body = {
        "booking_id": booking_id,
        "provider_ref": pi["provider_ref"],
        "status": "verified",
        "amount": pi["amount"],
        "currency": "USD",
    }

    # Missing or invalid signature must return 401
    assert client.post("/api/v1/payments/webhook", json=webhook_body).status_code == 401
    assert (
        client.post(
            "/api/v1/payments/webhook",
            json=webhook_body,
            headers={"X-Webhook-Signature": "deadbeef0000"},
        ).status_code
        == 401
    )

    # Valid canonical HMAC-SHA256 signature from payment-intent commits booking & verifies payment
    ok_resp = client.post(
        "/api/v1/payments/webhook",
        json=webhook_body,
        headers={"X-Webhook-Signature": pi["hmac_signature"]},
    )
    assert ok_resp.status_code == 200, ok_resp.text
    ok_data = ok_resp.json()
    assert ok_data["status"] == "confirmed"
    assert ok_data["payment"]["status"] == "verified"

    # Raw-body sha256=<hex> signature is also accepted for a second booking
    res2 = client.post(
        "/api/v1/bookings",
        json={"domain": "seat_booking", "resource_id": "A-9"},
        headers=headers,
    )
    assert res2.status_code == 200, res2.text
    booking_id_2 = res2.json()["booking_id"]
    pi2 = client.post(
        f"/api/v1/bookings/{booking_id_2}/payment-intent",
        json={"payment_method": "card", "currency": "USD"},
        headers=headers,
    ).json()
    webhook_body_2 = {
        "booking_id": booking_id_2,
        "provider_ref": pi2["provider_ref"],
        "status": "verified",
        "amount": pi2["amount"],
        "currency": "USD",
    }
    raw_bytes = json.dumps(webhook_body_2).encode("utf-8")
    valid_sig = hmac.new(b"test-webhook-secret-xyz", raw_bytes, hashlib.sha256).hexdigest()
    ok_resp_2 = client.post(
        "/api/v1/payments/webhook",
        content=raw_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": f"sha256={valid_sig}",
        },
    )
    assert ok_resp_2.status_code == 200, ok_resp_2.text
    assert ok_resp_2.json()["status"] == "confirmed"
    assert ok_resp_2.json()["payment"]["status"] == "verified"

    # AuditLog recorded for webhook
    from src.data.models import AuditLog

    db = SessionLocal()
    try:
        audit = (
            db.query(AuditLog)
            .filter(AuditLog.action == "payment.webhook_verified", AuditLog.target_id == booking_id)
            .first()
        )
        assert audit is not None
    finally:
        db.close()


def test_legacy_apps_redirects(isolated_client):
    client, _ = isolated_client
    expected = {
        "/apps/index.html": "/",
        "/apps/admin-dashboard/": "/admin/",
        "/apps/seat-booking-vendor/": "/book/seat_booking",
        "/apps/capacity-booking-vendor/": "/book/capacity_booking",
    }
    for old_path, target in expected.items():
        resp = client.get(old_path, follow_redirects=False)
        assert resp.status_code in (302, 307), f"{old_path} returned {resp.status_code}"
        assert resp.headers.get("location") == target
