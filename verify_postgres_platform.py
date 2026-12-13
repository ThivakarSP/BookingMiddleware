"""Exercise a running API against a dedicated PostgreSQL verification database."""
import argparse
import re
import secrets
import time
import uuid

import httpx
from sqlalchemy import text

from src.data.database import SessionLocal, engine
from src.data.models import Booking, User
from src.gateway.auth import hash_password


def verify(url):
    with engine.connect() as conn:
        assert engine.dialect.name == "postgresql"
        assert conn.scalar(text("SELECT current_database()")).startswith("booking_verify_")
    marker = uuid.uuid4().hex
    password = secrets.token_urlsafe(32)
    email = f"verify-{marker}@example.org"
    with SessionLocal.begin() as db:
        db.add(User(email=email, password_hash=hash_password(password), name="Verification", role="admin"))
    with httpx.Client(base_url=url, timeout=12) as api:
        for path in ("/", "/admin"):
            page = api.get(path)
            page.raise_for_status()
            asset = re.search(r'<script[^>]+src="([^"]+)"', page.text)
            assert asset and api.get(asset[1]).raise_for_status().content
        token = api.post("/api/v1/admin/auth/login", json={"email": email, "password": password}).raise_for_status().json()["access_token"]
        admin = {"Authorization": f"Bearer {token}"}
        headers = {"X-User-Id": marker}
        seat = {"domain": "seat_booking", "resource_id": f"Z-{uuid.uuid4().int}"}
        def book_seat(actor):
            return api.post("/api/v1/bookings", json=seat, headers={"X-User-Id": actor})
        initial = book_seat(marker+"a").raise_for_status().json()["id"]
        assert book_seat(marker+"b").status_code == 400
        api.post(f"/api/v1/bookings/{initial}/cancel").raise_for_status()
        replacement = book_seat(marker+"b").raise_for_status().json()["id"]
        assert api.post(f"/api/v1/admin/bookings/{initial}/force-confirm", headers=admin).status_code == 400
        api.post(f"/api/v1/bookings/{replacement}/cancel").raise_for_status()
        api.post(f"/api/v1/admin/bookings/{initial}/force-confirm", headers=admin).raise_for_status()
        def reserve(i, actor=headers):
            return api.post("/api/v1/bookings", headers=dict(actor, **{"Idempotency-Key": f"{marker}-{i}"}),
                            json={"domain": "capacity_booking", "resource_id": f"TEST_{marker.upper()}_{i}", "quantity": 2})
        first = reserve(0).raise_for_status().json()
        assert first["quantity"] == 2
        assert api.get("/api/v1/bookings/" + first["booking_id"]).raise_for_status().json()["id"] == first["id"]
        api.post(f"/api/v1/bookings/{first['id']}/cancel").raise_for_status()
        for i in range(1, 10):
            response = reserve(i)
            response.raise_for_status()
            if response.status_code == 202:
                message = response.json()["message_id"]
                break
        else:
            raise AssertionError("Expected a queued request")
        for _ in range(60):
            status = api.get(f"/api/v1/queue/{message}").raise_for_status().json()
            if status["status"] == "reserved":
                break
            assert not status["status"].startswith("failed"), status["status"]
            time.sleep(0.5)
        else:
            raise AssertionError("Queue worker timed out")
        with SessionLocal() as db:
            for bid in (first["id"], status["booking_id"]):
                row = db.get(Booking, uuid.UUID(bid))
                assert row and row.quantity == 2 and row.user_id == marker
        health = api.get("/api/v1/admin/system/health", headers=admin).raise_for_status().json()
        assert health["database"]["dialect"] == "postgresql" and health["status"] == "healthy"
        assert all(health["services"][name]["status"] == "up" for name in ("database", "redis", "rabbitmq"))
        print("Customer and admin assets, login, PostgreSQL direct and queued writes, and health passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    verify(parser.parse_args().url)

