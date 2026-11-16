"""
Concurrency evaluation: static vs adaptive rate limiting.
Compares p99 latency, queue depth, throughput, and rejection rate.
"""
import sys
import os
import time
import threading
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from src.gateway.api import app, Base, engine
from src.data.queue_client import queue_client_instance
from src.concurrency_controller.signal_collector import accumulator
from evaluation.metrics import p99_latency, p50_latency, throughput, print_table

STEPS = [(2, 10), (2, 50), (2, 100)]


def reset_state():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    accumulator.extract_and_reset()


def run_strategy(strategy: str) -> list:
    import src.gateway.middleware as mw
    import src.concurrency_controller.controller as cc
    mw.RATE_LIMIT_STRATEGY = strategy
    cc.RATE_LIMIT_STRATEGY = strategy

    reset_state()
    rows = []

    with TestClient(app) as client:
        # warm-up
        client.post("/bookings",
                    json={"domain": "seat_booking", "resource_id": "A-1"},
                    headers={"X-User-Id": "warmup"})
        accumulator.extract_and_reset()

        for duration, rps in STEPS:
            n = duration * rps
            counters = {"accepted": 0, "queued": 0, "rejected": 0}
            lock = threading.Lock()
            start = time.time()

            def send(i, _c=counters, _l=lock):
                try:
                    r = client.post(
                        "/bookings",
                        json={"domain": "seat_booking", "resource_id": "A-1"},
                        headers={"X-User-Id": f"eval_user_{i % 30}"},
                    )
                    key = "accepted" if r.status_code == 200 else "queued" if r.status_code == 202 else "rejected"
                except Exception:
                    key = "rejected"
                with _l:
                    _c[key] += 1

            with ThreadPoolExecutor(max_workers=min(rps, 50)) as pool:
                pool.map(send, range(n))

            elapsed = time.time() - start
            time.sleep(0.5)

            lats, errs, total = accumulator.extract_and_reset()
            q_depth = queue_client_instance.get_total_depth()

            rows.append({
                "rps": rps, "total": total,
                "accepted": counters["accepted"],
                "queued": counters["queued"],
                "rejected": counters["rejected"],
                "p50": p50_latency(lats),
                "p99": p99_latency(lats),
                "throughput": throughput(total, elapsed),
                "q_depth": q_depth,
                "errors": errs,
            })

    return rows


def run_concurrency_eval():
    print("Running static strategy...")
    static_rows = run_strategy("static")

    print("Running adaptive strategy...")
    adaptive_rows = run_strategy("adaptive")

    print("\n" + "=" * 80)
    print("  CONCURRENCY EVALUATION -- Static vs Adaptive Rate Limiting")
    print("=" * 80)

    table_rows = []
    for s, a in zip(static_rows, adaptive_rows):
        table_rows.append([
            s["rps"],
            s["p99"], a["p99"],
            s["queued"], a["queued"],
            s["rejected"], a["rejected"],
            s["q_depth"], a["q_depth"],
        ])

    print_table(
        ["RPS",
         "Static P99", "Adaptive P99",
         "Static Q", "Adaptive Q",
         "Static Rej", "Adaptive Rej",
         "Static Depth", "Adaptive Depth"],
        table_rows,
    )
    print()
    return static_rows, adaptive_rows


if __name__ == "__main__":
    run_concurrency_eval()
