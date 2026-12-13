import asyncio
from src.gateway.metrics import PROCESSED
from src.engine.state_store import get_booking_for_update
from src.data.queue_client import queue_client_instance
from src.data.models import FraudScore
from src.fraud_scoring.llm_scorer import scorer_instance
from src.fraud_scoring.ml_scorer import adjudicate
from datetime import datetime, timezone
from src.engine.booking_engine import BookingEngine
from typing import Dict
import uuid

MAX_RETRIES = 3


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
            extra_data = dict(extra_data, resource_id=payload.get("resource_id"))
            score, effects, stage, llm_score, factors, cancel = await adjudicate(
                domain, user_id, extra_data, scorer_instance)

            db = db_session_factory()
            try:
                fs = FraudScore(
                    booking_id=uuid.UUID(booking_id),
                    pre_filter_result="flag",
                    ml_score=score, scoring_stage=stage, scored_at=datetime.now(timezone.utc),
                    ml_details={"raw_probability_contributions": effects, "decision": "cancel" if cancel else "pass"},
                    llm_score=llm_score,
                    llm_reasoning=", ".join(factors)
                )
                db.add(fs)

                if cancel:
                    booking = get_booking_for_update(db, uuid.UUID(booking_id))
                    if booking is None or booking.domain != domain:
                        raise ValueError("Fraud message does not match a booking")
                    # Fraud intervention can revoke a confirmed reservation independently
                    # of the customer's voluntary cancellation policy.
                    if booking.status in ("pending", "confirmed"):
                        booking.status = "cancelled"

                db.commit()
            finally:
                db.close()

            await queue_client_instance.async_ack(message_id)
            PROCESSED.labels('fraud_scoring', 'evaluated').inc()

        except Exception as e:
            err_str = str(e)
            PROCESSED.labels('fraud_scoring', 'retry' if msg.retry_count < MAX_RETRIES or '429' in err_str or 'RESOURCE_EXHAUSTED' in err_str else 'failed').inc()
            if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                # Quota error — requeue without burning retry_count
                print(f"Fraud worker: LLM quota hit for {message_id}, requeueing")
                await queue_client_instance.async_requeue_no_retry("fraud_scoring", message_id)
            elif msg.retry_count >= MAX_RETRIES:
                print(f"Fraud worker: max retries for {message_id}, dropping")
                await queue_client_instance.async_ack(message_id)
            else:
                print(f"Fraud worker error for {message_id}: {type(e).__name__}")
                await queue_client_instance.async_nack_and_requeue("fraud_scoring", message_id)
