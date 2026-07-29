import asyncio
from typing import Dict, Any
from sqlalchemy.exc import SQLAlchemyError
from src.data.queue_client import queue_client_instance
from src.engine.booking_engine import BookingEngine

MAX_RETRIES = 3


async def run_queue_worker(db_session_factory, engines_map: Dict[str, BookingEngine], worker_id: int):
    while True:
        processed_any = False

        for domain, engine in engines_map.items():
            msg = await queue_client_instance.async_dequeue(domain)
            if not msg:
                continue

            processed_any = True
            payload    = msg.payload
            message_id = msg.message_id

            # Pace worker at ~10 req/s
            await asyncio.sleep(0.1)

            from src.fraud_scoring.pre_filter import evaluate_pre_filter
            from src.data.models import FraudScore

            pre_filter_result = evaluate_pre_filter(payload['user_id'], payload.get('extra_data', {}))

            if pre_filter_result == 'block':
                with db_session_factory() as db:
                    db.add(FraudScore(booking_id=None, pre_filter_result="block"))
                    db.commit()
                await queue_client_instance.async_set_status(message_id, "failed: fraud rejected")
                await queue_client_instance.async_ack(message_id)
                continue

            try:
                with db_session_factory() as db:
                    resource_id = payload['resource_id']
                    user_id     = payload['user_id']
                    extra_data  = payload.get('extra_data', None)

                    booking = engine.reserve(db, resource_id, user_id, extra_data)

                    if pre_filter_result == 'flag':
                        fpayload = payload.copy()
                        fpayload['booking_id'] = str(booking.id)
                        await queue_client_instance.async_enqueue('fraud_scoring', fpayload)
                    else:
                        db.add(FraudScore(booking_id=booking.id, pre_filter_result="pass"))

                    db.commit()

                await queue_client_instance.async_set_status(message_id, "confirmed", str(booking.id))
                await queue_client_instance.async_ack(message_id)

            except ValueError as e:
                await queue_client_instance.async_set_status(message_id, f"failed: {e}")
                await queue_client_instance.async_ack(message_id)
            except SQLAlchemyError:
                if msg.retry_count >= MAX_RETRIES:
                    await queue_client_instance.async_set_status(message_id, "failed: max retries exceeded")
                    await queue_client_instance.async_ack(message_id)
                else:
                    await queue_client_instance.async_nack_and_requeue(domain, message_id)
            except Exception as e:
                await queue_client_instance.async_set_status(message_id, f"failed: unexpected error {e}")
                await queue_client_instance.async_ack(message_id)

        if not processed_any:
            await asyncio.sleep(1.0)
