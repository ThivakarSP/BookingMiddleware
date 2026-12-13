import threading
import time
from typing import Any, Dict, List, Tuple
from pydantic import BaseModel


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
        self._workers: Dict[Any, Dict[str, Any]] = {}
        self._busy_seconds = 0.0
        self._window_start = time.monotonic()

    def record_request(self, latency_ms: float, is_error: bool):
        with self.lock:
            self.latencies_ms.append(latency_ms)
            self.total_count += 1
            if is_error:
                self.error_count += 1

    def register_worker(self, worker_id: Any) -> None:
        now = time.monotonic()
        with self.lock:
            if worker_id not in self._workers:
                self._workers[worker_id] = {"busy": False, "changed_at": now}

    def set_worker_busy(self, worker_id: Any, busy: bool) -> None:
        now = time.monotonic()
        with self.lock:
            state = self._workers.get(worker_id)
            if state is None:
                state = {"busy": False, "changed_at": now}
                self._workers[worker_id] = state
            if state["busy"]:
                self._busy_seconds += max(0.0, now - state["changed_at"])
            state["busy"] = bool(busy)
            state["changed_at"] = now
            from src.gateway.metrics import UTIL
            UTIL.set(100 * sum(w['busy'] for w in self._workers.values()) / len(self._workers))

    def extract_worker_utilization(self) -> float:
        now = time.monotonic()
        with self.lock:
            if not self._workers:
                self._busy_seconds = 0.0
                self._window_start = now
                return 0.0

            busy_total = self._busy_seconds
            for state in self._workers.values():
                if state["busy"]:
                    busy_total += max(0.0, now - state["changed_at"])
                    state["changed_at"] = now

            window_secs = max(now - self._window_start, 1e-6)
            capacity_secs = len(self._workers) * window_secs
            self._busy_seconds = 0.0
            self._window_start = now

            pct = (busy_total / capacity_secs) * 100.0
            return round(min(100.0, max(0.0, pct)), 2)

    def extract_and_reset(self) -> Tuple[List[float], int, int]:
        with self.lock:
            latencies = self.latencies_ms
            errors = self.error_count
            total = self.total_count
            self.latencies_ms = []
            self.error_count = 0
            self.total_count = 0
        return latencies, errors, total


# Global singleton populated by MetricsMiddleware in api.py
accumulator = MetricsAccumulator()


def collect_signals() -> SystemSignals:
    latencies, errors, total = accumulator.extract_and_reset()
    worker_util = accumulator.extract_worker_utilization()

    p99_lat = 0.0
    error_rate = 0.0
    if total > 0:
        latencies.sort()
        idx = int(len(latencies) * 0.99)
        p99_lat = latencies[min(idx, len(latencies) - 1)]
        error_rate = (errors / total) * 100.0

    # get_total_depth() uses _run() which calls run_coroutine_threadsafe —
    # safe to call from sync context but NOT from inside the async controller loop.
    # The controller loop calls collect_signals() so we must NOT call get_total_depth() here.
    # Queue depth is read directly by the controller via its own async Redis connection.
    return SystemSignals(
        p99_latency_ms=p99_lat,
        queue_depth=0,
        worker_utilization_percent=worker_util,
        error_rate_percent=error_rate,
    )
