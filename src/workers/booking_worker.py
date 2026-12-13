import asyncio
from src.gateway.metrics import PROCESSED
from typing import Dict, Any
from sqlalchemy.exc import SQLAlchemyError
from src.concurrency_controller.signal_collector import accumulator
from src.data.queue_client import queue_client_instance
from src.engine.booking_engine import BookingEngine

MAX_RETRIES = 3


async def run_queue_worker(db_session_factory, engines_map: Dict[str, BookingEngine], worker_id: int):
    accumulator.register_worker(worker_id)
    while True:
        processed_any = False

        for domain, engine in engines_map.items():
            msg = await queue_client_instance.async_dequeue(domain)
            if not msg:
                continue

            processed_any = True
            accumulator.set_worker_busy(worker_id, True)
            try:
                payload    = msg.payload
                message_id = msg.message_id

                # Pace worker at ~10 req/s
                await asyncio.sleep(0.1)

                from src.data.models import FraudScore

                # pre_filter was already run in the API before queuing.
                # Read the result from the payload instead of re-running it,
                # which would double-count velocity and wrongly block users.
                pre_filter_result = payload.get('pre_filter_result', 'pass')

                try:
                    booking_id = ""
                    flagged = []
                    db = db_session_factory()
                    try:
                        resource_id = payload.get('resource_id', '')
                        user_id     = payload.get('user_id', 'anonymous')
                        extra_data  = payload.get('extra_data') or {}

                        key = payload.get("idempotency_key") or f"queue-{message_id}"
                        if payload.get("resource_ids"):
                            bookings = engine.reserve_batch(db, payload["resource_ids"], user_id, extra_data, key)
                        else:
                            bookings = [engine.reserve(db, resource_id, user_id, extra_data,
                                                       quantity=payload.get("quantity", 1), idempotency_key=key)]
                        booking_id = str(bookings[0].id)
                        for booking in bookings:
                            if pre_filter_result == 'flag':
                                flagged.append(dict(payload, booking_id=str(booking.id), resource_id=booking.resource_id))
                            else:
                                db.add(FraudScore(booking_id=booking.id, pre_filter_result="pass"))

                        db.commit()
                    except Exception:
                        db.rollback()
                        raise
                    finally:
                        db.close()

                    for fpayload in flagged:
                        await queue_client_instance.async_enqueue('fraud_scoring', fpayload)

                    PROCESSED.labels(domain, 'reserved').inc()
                    await queue_client_instance.async_set_status(message_id, "reserved", booking_id)
                    await queue_client_instance.async_ack(message_id)

                except ValueError as e:
                    PROCESSED.labels(domain, 'rejected').inc()
                    await queue_client_instance.async_set_status(message_id, f"failed: {e}")
                    await queue_client_instance.async_ack(message_id)
                except SQLAlchemyError:
                    PROCESSED.labels(domain, 'failed' if msg.retry_count >= MAX_RETRIES else 'retry').inc()
                    if msg.retry_count >= MAX_RETRIES:
                        await queue_client_instance.async_set_status(message_id, "failed: max retries exceeded")
                        await queue_client_instance.async_ack(message_id)
                    else:
                        await queue_client_instance.async_nack_and_requeue(domain, message_id)
                except Exception as e:
                    PROCESSED.labels(domain, 'failed').inc()
                    await queue_client_instance.async_set_status(message_id, f"failed: unexpected error {e}")
                    await queue_client_instance.async_ack(message_id)
            finally:
                accumulator.set_worker_busy(worker_id, False)

        if not processed_any:
            await asyncio.sleep(1.0)
