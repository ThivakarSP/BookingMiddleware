import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import time
from typing import Dict

from prometheus_client import start_http_server
from src.gateway import metrics
from src.anomaly.detector import run_anomaly_detector
from src.concurrency_controller.controller import run_controller_loop
from src.data.database import SessionLocal, engine
from src.data.models import Base, ensure_schema_updates
from src.data.queue_client import queue_client_instance
from src.engine import state_store
from src.engine.booking_engine import BookingEngine
from src.engine.config_loader import load_domain_config
from src.workers.booking_worker import run_queue_worker
from src.workers.fraud_worker import run_fraud_worker


def load_engines(config_dir: Path = Path("config/domains")) -> Dict[str, BookingEngine]:
    engines: Dict[str, BookingEngine] = {}
    for filepath in sorted(config_dir.glob("*.yaml")):
        cfg = load_domain_config(filepath)
        engines[cfg.domain_name] = BookingEngine(cfg)
    return engines


async def run_hold_expiration_sweeper(db_session_factory, interval_secs: int = 10) -> None:
    """Periodically transition expired pending holds to 'expired'."""
    while True:
        try:
            db = db_session_factory()
            try:
                state_store.expire_stale_holds(db)
                db.commit()
                metrics.sample_holds(db)
            finally:
                db.close()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"Hold expiration sweeper error: {exc}")
        await asyncio.sleep(interval_secs)


async def run_worker_heartbeat(worker_count: int, interval_secs: int = 5, ttl_secs: int = 20) -> None:
    """Publish worker:heartbeat to Redis every 5s with a 20s TTL."""
    while True:
        try:
            r = await queue_client_instance._aredis()
            payload = {
                "pid": os.getpid(),
                "ts": time.time(),
                "iso": datetime.now(timezone.utc).isoformat(),
                "worker_count": worker_count,
            }
            await r.set("worker:heartbeat", json.dumps(payload), ex=ttl_secs)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"Worker heartbeat error: {exc}")
        await asyncio.sleep(interval_secs)


async def run_workers_forever() -> None:
    """Start and supervise all background workers until SIGINT/SIGTERM."""
    if engine.dialect.name == 'sqlite':
        Base.metadata.create_all(bind=engine)
        ensure_schema_updates(engine)

    queue_client_instance._connection = None
    queue_client_instance._publish_channel = None
    queue_client_instance._consume_channel = None
    queue_client_instance._redis_async = None

    engines = load_engines()
    metrics.domain_types.update({name: service.config.booking_type for name, service in engines.items()})
    server, _ = start_http_server(int(os.getenv('WORKER_METRICS_PORT', '9101')), registry=metrics.REGISTRY)
    worker_count = max(1, int(os.getenv("WORKER_COUNT", "2")))

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _trigger_stop(*_args):
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _trigger_stop)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, _trigger_stop)

    tasks = [
        asyncio.create_task(run_controller_loop(SessionLocal), name="aimd_controller"),
        *[
            asyncio.create_task(
                run_queue_worker(SessionLocal, engines, i),
                name=f"booking_worker_{i}",
            )
            for i in range(worker_count)
        ],
        asyncio.create_task(run_fraud_worker(SessionLocal, engines), name="fraud_worker"),
        asyncio.create_task(run_anomaly_detector(SessionLocal), name="anomaly_detector"),
        asyncio.create_task(run_hold_expiration_sweeper(SessionLocal), name="hold_sweeper"),
        asyncio.create_task(run_worker_heartbeat(worker_count), name="worker_heartbeat"),
    ]

    print(f"Standalone worker started (pid={os.getpid()}, booking_workers={worker_count})")
    try:
        await stop_event.wait()
    finally:
        server.shutdown()
        server.server_close()
        print("Shutting down standalone worker...")
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if queue_client_instance._connection and not queue_client_instance._connection.is_closed:
            await queue_client_instance._connection.close()
        if queue_client_instance._redis_async is not None:
            await queue_client_instance._redis_async.aclose()


def main() -> None:
    try:
        asyncio.run(run_workers_forever())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
