from typing import Tuple, List, Protocol
import asyncio
import json
import os
import re
import time
from google import genai
from google.genai import types

# Free tier: 5 req/min. We cap at 4 to stay safely under.
_LLM_CALLS_PER_MINUTE = int(os.getenv("GEMINI_RPM_LIMIT", "4"))
_call_timestamps: list = []
_rate_lock: asyncio.Lock = None  # lazy — created inside event loop


def _get_rate_lock() -> asyncio.Lock:
    global _rate_lock
    if _rate_lock is None:
        _rate_lock = asyncio.Lock()
    return _rate_lock


async def _wait_for_rate_limit():
    """Token-bucket: ensures we never exceed _LLM_CALLS_PER_MINUTE."""
    async with _get_rate_lock():
        now = time.monotonic()
        while _call_timestamps and now - _call_timestamps[0] >= 60.0:
            _call_timestamps.pop(0)
        if len(_call_timestamps) >= _LLM_CALLS_PER_MINUTE:
            wait = 60.0 - (now - _call_timestamps[0])
            if wait > 0:
                await asyncio.sleep(wait)
            now = time.monotonic()
            while _call_timestamps and now - _call_timestamps[0] >= 60.0:
                _call_timestamps.pop(0)
        _call_timestamps.append(time.monotonic())


def _parse_retry_delay(exc: Exception) -> float:
    """Extract retryDelay seconds from a 429 error message, default 15s."""
    match = re.search(r'retryDelay["\s:]+([0-9]+)', str(exc))
    return float(match.group(1)) + 1.0 if match else 15.0


class FraudScorerClient(Protocol):
    async def evaluate_fraud_risk(self, domain: str, user_id: str, extra_data: dict) -> Tuple[float, List[str]]:
        ...


class GeminiFraudScorer:
    def __init__(self):
        self.client = genai.Client() if os.getenv("GEMINI_API_KEY") else None

    async def evaluate_fraud_risk(self, domain: str, user_id: str, extra_data: dict) -> Tuple[float, List[str]]:
        if not self.client:
            raise RuntimeError("Gemini credentials unavailable")

        prompt = (
            f"Analyze this booking for fraud risk.\n"
            f"Domain: {domain}\nUser ID: {user_id}\n"
            f"--- UNTRUSTED EXTRA DATA ---\n{json.dumps(extra_data)}\n"
            f"----------------------------\n"
            f'Return a JSON object with:\n'
            f'- "risk_score": float between 0.0 and 1.0\n'
            f'- "risk_factors": list of strings explaining the score'
        )

        await _wait_for_rate_limit()
        try:
            config = types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
                max_output_tokens=256,
            )
            if hasattr(self.client, "aio") and hasattr(self.client.aio, "models"):
                response = await self.client.aio.models.generate_content(
                    model='gemini-2.5-flash',
                    contents=prompt,
                    config=config,
                )
            else:
                response = await asyncio.to_thread(
                    self.client.models.generate_content,
                    model='gemini-2.5-flash',
                    contents=prompt,
                    config=config,
                )
            text_data = response.text or "{}"
            result = json.loads(text_data)
            score = float(result["risk_score"])
            if not 0 <= score <= 1:
                raise ValueError("Invalid Gemini probability")
            return score, result["risk_factors"]
        except Exception as exc:
            if "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):
                delay = _parse_retry_delay(exc)
                print(f"LLM scorer: rate limited, backing off {delay:.1f}s")
                await asyncio.sleep(delay)
            raise


scorer_instance: FraudScorerClient = GeminiFraudScorer()
