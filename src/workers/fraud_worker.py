import asyncio
from sqlalchemy.exc import SQLAlchemyError
from src.data.queue_client import queue_client_instance
from src.data.models import FraudScore, Booking
from src.fraud_scoring.llm_scorer import scorer_instance
from src.engine.booking_engine import BookingEngine
from typing import Dict
import yaml
import os
import uuid

config_path = os.path.join(os.path.dirname(__file__), '../../config/fraud_rules.yaml')
with open(config_path, 'r') as f:
    RULES = yaml.safe_load(f)

MAX_RETRIES      = 3
CANCEL_THRESHOLD = RULES['llm_scorer']['cancel_threshold']


async def run_fraud_worker(db_session_factory, engines_map: Dict[str, BookingEngine]):
    while True:
        msg = await queue_client_instance.async_dequeue("fraud_scoring")
        if not msg:
            await asyncio.sleep(1.0)
            continue

        payload    = msg.payload
        message_id = msg.message_id

        booking_id = payload.get('booking_id', '')
        domain     = payload.get('domain', '')
        user_id    = payload.get('user_id', 'anonymous')
        extra_data = payload.get('extra_data') or {}

        if not booking_id or not domain:
            print(f"Fraud worker: malformed message {message_id}, missing booking_id or domain")
            await queue_client_instance.async_ack(message_id)
            continue

        try:
            score, factors = await scorer_instance.evaluate_fraud_risk(domain, user_id, extra_data)

            db = db_session_factory()
            try:
                fs = FraudScore(
                    booking_id=uuid.UUID(booking_id),
                    pre_filter_result="flag",
                    llm_score=score,
                    llm_reasoning=", ".join(factors)
                )
                db.add(fs)

                if score >= CANCEL_THRESHOLD:
                    engine = engines_map.get(domain)
                    if engine:
                        try:
                            engine.cancel(db, uuid.UUID(booking_id))
                        except ValueError:
                            pass

                db.commit()
            finally:
                db.close()

            await queue_client_instance.async_ack(message_id)

        except Exception as e:
            err_str = str(e)
            if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                # Quota error — requeue without burning retry_count
                print(f"Fraud worker: LLM quota hit for {message_id}, requeueing")
                await queue_client_instance.async_requeue_no_retry("fraud_scoring", message_id)
            elif msg.retry_count >= MAX_RETRIES:
                print(f"Fraud worker: max retries for {message_id}, dropping")
                await queue_client_instance.async_ack(message_id)
            else:
                print(f"Fraud worker error for {message_id}: {e}")
                await queue_client_instance.async_nack_and_requeue("fraud_scoring", message_id)
