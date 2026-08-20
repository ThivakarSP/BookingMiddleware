import threading
from pydantic import BaseModel
from typing import List, Tuple


class SystemSignals(BaseModel):
    p99_latency_ms: float
    queue_depth: int
    worker_utilization_percent: float
    error_rate_percent: float


class MetricsAccumulator:
    def __init__(self):
        self.lock = threading.Lock()
        self.latencies_ms: List[float] = []
        self.error_count = 0
        self.total_count = 0

    def record_request(self, latency_ms: float, is_error: bool):
        with self.lock:
            self.latencies_ms.append(latency_ms)
            self.total_count += 1
            if is_error:
                self.error_count += 1

    def extract_and_reset(self) -> Tuple[List[float], int, int]:
        with self.lock:
            latencies = self.latencies_ms
            errors    = self.error_count
            total     = self.total_count
            self.latencies_ms = []
            self.error_count  = 0
            self.total_count  = 0
        return latencies, errors, total


# Global singleton populated by MetricsMiddleware in api.py
accumulator = MetricsAccumulator()


def collect_signals() -> SystemSignals:
    latencies, errors, total = accumulator.extract_and_reset()

    p99_lat    = 0.0
    error_rate = 0.0
    if total > 0:
        latencies.sort()
        idx     = int(len(latencies) * 0.99)
        p99_lat = latencies[min(idx, len(latencies) - 1)]
        error_rate = (errors / total) * 100.0

    # get_total_depth() uses _run() which calls run_coroutine_threadsafe —
    # safe to call from sync context but NOT from inside the async controller loop.
    # The controller loop calls collect_signals() so we must NOT call get_total_depth() here.
    # Queue depth is read directly by the controller via its own async Redis connection.
    return SystemSignals(
        p99_latency_ms=p99_lat,
        queue_depth=0,
        worker_utilization_percent=50.0,
        error_rate_percent=error_rate,
    )
