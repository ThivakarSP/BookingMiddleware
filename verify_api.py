import os
import sys
import tempfile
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
        db_path = Path(tmpdir) / "verify_api.db"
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

        prev_embedded = os.environ.get("EMBEDDED_WORKERS")
        prev_api_engine = api_mod.engine
        prev_api_session = api_mod.SessionLocal
        prev_factory = app.state.session_local

        os.environ["EMBEDDED_WORKERS"] = "false"
        api_mod.engine = test_engine
        api_mod.SessionLocal = TestSessionLocal
        app.dependency_overrides[get_db] = override_get_db
        app.state.session_local = TestSessionLocal
        set_session_factory(TestSessionLocal)

        user_id = f"verify_api_{uuid.uuid4().hex[:8]}"
        try:
            with TestClient(app) as client:
                # per_user limit = 5
                for i in range(5):
                    resp = client.post(
                        "/bookings",
                        json={"domain": "seat_booking", "resource_id": f"B-{100 + i}"},
                        headers={"X-User-Id": user_id},
                    )
                    if resp.status_code != 200:
                        print(f"Failed at {i}: {resp.status_code} {resp.text}")
                        sys.exit(1)

                # 6th should be queued (202)
                resp = client.post(
                    "/bookings",
                    json={"domain": "seat_booking", "resource_id": "B-105"},
                    headers={"X-User-Id": user_id},
                )
                if resp.status_code != 202:
                    print(f"Failed to queue! Status: {resp.status_code} {resp.text}")
                    sys.exit(1)

            print("Rate limit test passed successfully!")
        finally:
            if prev_embedded is None:
                os.environ.pop("EMBEDDED_WORKERS", None)
            else:
                os.environ["EMBEDDED_WORKERS"] = prev_embedded
            app.dependency_overrides.pop(get_db, None)
            api_mod.engine = prev_api_engine
            api_mod.SessionLocal = prev_api_session
            app.state.session_local = prev_factory
            set_session_factory(prev_factory)
            test_engine.dispose()


if __name__ == "__main__":
    run_test()
