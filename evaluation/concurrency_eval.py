import sys
import os
import time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from fastapi.testclient import TestClient
from src.gateway.api import app, SessionLocal, Base, engine
from src.data.queue_client import queue_client_instance
from src.concurrency_controller.signal_collector import accumulator

STEPS = [(2, 10), (2, 50), (2, 100)] # (duration_sec, rps) 

def reset_state():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    queue_client_instance._in_flight.clear()
    accumulator.extract_and_reset()

def run_strategy(strategy: str):
    import src.gateway.middleware as mw
    import src.concurrency_controller.controller as cc
    mw.RATE_LIMIT_STRATEGY = strategy
    cc.RATE_LIMIT_STRATEGY = strategy
    
    reset_state()
    results = []
    
    with TestClient(app) as client:
        # Pre-warm DB
        client.post("/bookings", json={"domain": "seat_booking", "resource_id": "warmup"}, headers={"X-User-Id": "eval_user"})
        accumulator.extract_and_reset()
        
        for duration, rps in STEPS:
            print(f"[{strategy}] Running load ramp: {rps} RPS for {duration} seconds...")
            
            req_count = duration * rps
            
            def send_req(_):
                try:
                    client.post("/bookings", json={"domain": "seat_booking", "resource_id": "L-101"}, headers={"X-User-Id": "eval_user"})
                except Exception as e:
                    print(f"Request error: {e}")
                
            with ThreadPoolExecutor(max_workers=min(rps, 50)) as pool:
                pool.map(send_req, range(req_count))
                
            # Allow background workers a tiny bit of time to drain queue if they can
            time.sleep(1)
            
            latencies, errors, total = accumulator.extract_and_reset()
            p99 = 0.0
            if total > 0:
                latencies.sort()
                p99 = latencies[min(int(len(latencies) * 0.99), len(latencies)-1)]
                
            q_depth = queue_client_instance.get_total_depth()
            
            results.append({
                "rps": rps,
                "p99": p99,
                "q_depth": q_depth,
                "errors": errors,
                "total": total
            })
            
    return results

def run_concurrency_eval():
    static_res = run_strategy('static')
    adaptive_res = run_strategy('adaptive')
    
    print("\n--- Concurrency Evaluation Metrics ---")
    print(f"{'RPS':<10} | {'Static P99 (ms)':<15} | {'Adaptive P99 (ms)':<17} | {'Static Q-Depth':<15} | {'Adaptive Q-Depth':<17} | {'Static Errs':<12} | {'Adaptive Errs':<14}")
    print("-" * 115)
    
    for i in range(len(STEPS)):
        print(f"{static_res[i]['rps']:<10} | {static_res[i]['p99']:<15.1f} | {adaptive_res[i]['p99']:<17.1f} | {static_res[i]['q_depth']:<15} | {adaptive_res[i]['q_depth']:<17} | {static_res[i]['errors']:<12} | {adaptive_res[i]['errors']:<14}")

if __name__ == "__main__":
    run_concurrency_eval()
