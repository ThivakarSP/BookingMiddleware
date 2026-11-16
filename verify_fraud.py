import sys
import os
import time
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
from fastapi.testclient import TestClient
from src.gateway.api import app, SessionLocal
from src.data.models import FraudScore

def run_test():
    with TestClient(app) as client:
        # 1. Block test (scammer_99)
        resp1 = client.post("/bookings", json={"domain": "seat_booking", "resource_id": "F-101"}, headers={"X-User-Id": "scammer_99"})
        assert resp1.status_code == 403, f"Expected 403, got {resp1.status_code}"
        print("Block test passed.")
        
        # 2. Block test (impossible travel)
        resp2 = client.post("/bookings", json={"domain": "seat_booking", "resource_id": "F-102", "extra_data": {"travel_time_mins": 5, "distance_km": 100}}, headers={"X-User-Id": "normal_1"})
        assert resp2.status_code == 403, f"Expected 403, got {resp2.status_code}"
        print("Impossible travel test passed.")
        
        # 3. Pass test (normal)
        resp3 = client.post("/bookings", json={"domain": "seat_booking", "resource_id": "F-103", "extra_data": {"travel_time_mins": 120, "distance_km": 100}}, headers={"X-User-Id": "normal_2"})
        assert resp3.status_code == 200, f"Expected 200, got {resp3.status_code}"
        print("Pass test passed.")
        
        # 4. Flag test (bulk order triggers LLM scoring)
        resp4 = client.post("/bookings", json={"domain": "seat_booking", "resource_id": "F-104", "extra_data": {"bulk_order": True}}, headers={"X-User-Id": "normal_3"})
        assert resp4.status_code == 200, f"Expected 200, got {resp4.status_code}"
        print("Flag test passed (API level).")
        
        # Wait for async fraud worker to process the queue
        time.sleep(2)
        
        # Verify in DB
        db = SessionLocal()
        scores = db.query(FraudScore).all()
        for s in scores:
            print(f"FraudScore id={s.id}, booking={s.booking_id}, pre_filter={s.pre_filter_result}, score={s.llm_score}, reason={s.llm_reasoning}")
        db.close()

if __name__ == "__main__":
    run_test()
