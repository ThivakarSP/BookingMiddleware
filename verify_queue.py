import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from src.data.models import Base, ensure_schema_updates
import src.gateway.api as api_mod
from src.gateway.api import app
from src.gateway.auth import get_db, set_session_factory


def run_test():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "verify_queue.db"
        test_engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )

        @event.listens_for(test_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

        Base.metadata.create_all(bind=test_engine)
        ensure_schema_updates(test_engine)
        TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

        def override_get_db():
            db = TestSessionLocal()
            try:
                yield db
            finally:
                db.close()

        prev_worker_count = os.environ.get("WORKER_COUNT")
        prev_api_engine = api_mod.engine
        prev_api_session = api_mod.SessionLocal
        prev_state_session = app.state.session_local

        os.environ["WORKER_COUNT"] = "1"
        api_mod.engine = test_engine
        api_mod.SessionLocal = TestSessionLocal
        app.state.session_local = TestSessionLocal
        app.dependency_overrides[get_db] = override_get_db
        set_session_factory(TestSessionLocal)

        user_id = f"queue_user_{uuid.uuid4().hex[:8]}"
        seat_base = (uuid.uuid4().int % 800000) + 100000
        try:
            with TestClient(app) as client:
                message_id = None
                for i in range(10):
                    resp = client.post(
                        "/bookings",
                        json={"domain": "seat_booking", "resource_id": f"Z-{seat_base + i}"},
                        headers={"X-User-Id": user_id},
                    )
                    if resp.status_code == 202:
                        print(f"Request {i} was queued! {resp.json()}")
                        message_id = resp.json()["message_id"]
                        break

                if not message_id:
                    print("Failed: No requests were queued.")
                    sys.exit(1)

                # Poll queue status until worker marks it reserved or confirmed
                for _ in range(60):
                    resp = client.get(f"/queue/{message_id}")
                    status = resp.json().get("status")
                    print(f"Status: {status}")
                    if status in ("reserved", "confirmed"):
                        print("Queue test passed successfully!")
                        return
                    if isinstance(status, str) and status.startswith("failed"):
                        print(f"Failed: Queue message entered failure state: {status}")
                        sys.exit(1)
                    time.sleep(0.5)

                print("Failed: Queue message was never reserved/confirmed.")
                sys.exit(1)
        finally:
            if prev_worker_count is None:
                os.environ.pop("WORKER_COUNT", None)
            else:
                os.environ["WORKER_COUNT"] = prev_worker_count
            app.dependency_overrides.pop(get_db, None)
            api_mod.engine = prev_api_engine
            api_mod.SessionLocal = prev_api_session
            app.state.session_local = prev_state_session
            set_session_factory(prev_api_session)
            test_engine.dispose()


if __name__ == "__main__":
    run_test()
