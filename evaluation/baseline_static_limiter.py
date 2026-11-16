"""
Baseline static rate limiter evaluation.
Sends requests at increasing RPS with RATE_LIMIT_STRATEGY=static
and records accepted, queued (202), or rejected counts.
"""
import sys
import os
import time
import threading
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from src.gateway.api import app, Base, engine
from src.concurrency_controller.signal_collector import accumulator
from evaluation.metrics import p99_latency, throughput, print_table

STEPS = [(2, 10), (2, 50), (2, 100)]


def run_baseline():
    import src.gateway.middleware as mw
    import src.concurrency_controller.controller as cc
    mw.RATE_LIMIT_STRATEGY = "static"
    cc.RATE_LIMIT_STRATEGY = "static"

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    accumulator.extract_and_reset()

    rows = []

    with TestClient(app) as client:
        for duration, rps in STEPS:
            n = duration * rps
            counters = {"accepted": 0, "queued": 0, "rejected": 0}
            lock = threading.Lock()
            start = time.time()

            def send(i, _counters=counters, _lock=lock):
                try:
                    r = client.post(
                        "/bookings",
                        json={"domain": "seat_booking", "resource_id": "A-1"},
                        headers={"X-User-Id": f"baseline_user_{i % 20}"},
                    )
                    key = "accepted" if r.status_code == 200 else "queued" if r.status_code == 202 else "rejected"
                except Exception:
                    key = "rejected"
                with _lock:
                    _counters[key] += 1

            with ThreadPoolExecutor(max_workers=min(rps, 50)) as pool:
                pool.map(send, range(n))

            elapsed = time.time() - start
            lats, errs, total = accumulator.extract_and_reset()

            rows.append([
                rps, total,
                counters["accepted"], counters["queued"], counters["rejected"],
                p99_latency(lats), throughput(total, elapsed),
            ])

    print("\n" + "=" * 65)
    print("  BASELINE STATIC RATE LIMITER")
    print("=" * 65)
    print_table(
        ["RPS", "Total", "Accepted", "Queued", "Rejected", "P99(ms)", "Throughput"],
        rows,
    )
    print()
    return rows


if __name__ == "__main__":
    run_baseline()
