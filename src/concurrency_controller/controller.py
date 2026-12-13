"""
AIMD concurrency controller.

In adaptive mode the controller reads current limits from Redis
(rl:limit:<scope>:<scope_key>), applies the AIMD policy, and writes
the new limit back.  The SQLite RateLimitState table is no longer
used for limit storage — Redis is the single source of truth.

Static mode: loop sleeps and does nothing (same as before).
"""

import asyncio
import os

import redis.asyncio as aioredis

from src.gateway.metrics import LIMIT
from src.concurrency_controller import policy, signal_collector

RATE_LIMIT_STRATEGY = os.getenv("RATE_LIMIT_STRATEGY", "static")
REDIS_URL           = os.getenv("REDIS_URL", "redis://localhost:6379/0")

import yaml
with open("config/rate_limit_defaults.yaml") as f:
    _DEFAULTS = yaml.safe_load(f)["limits"]

# Scopes managed by the adaptive controller
_ADAPTIVE_SCOPES = {
    "global":     ("global",  _DEFAULTS.get("global",     1000)),
    "per_domain": ("*",       _DEFAULTS.get("per_domain",  200)),
}


async def run_controller_loop(db_session_factory):
    """
    db_session_factory is kept in the signature so api.py lifespan
    doesn't need to change, but it is not used here.
    """
    r = aioredis.from_url(REDIS_URL, decode_responses=True)

    while True:
        try:
            if RATE_LIMIT_STRATEGY == "adaptive":
                signals = signal_collector.collect_signals()

                # Read queue depth directly via async Redis (avoids deadlock
                # that would occur if we called queue_client_instance.get_total_depth()
                # from inside this async loop)
                known_queues = await r.smembers("mq:known_queues")
                queue_depth = 0
                for qname in known_queues:
                    try:
                        depth_val = await r.get(f"mq:depth:{qname}")
                        if depth_val:
                            queue_depth += int(depth_val)
                    except Exception:
                        pass
                signals = signals.model_copy(update={"queue_depth": queue_depth})

                # Enumerate all known limit keys in Redis
                keys = await r.keys("rl:limit:*")

                # If no keys yet, seed defaults
                if not keys:
                    for scope, (scope_key, default) in _ADAPTIVE_SCOPES.items():
                        rkey = f"rl:limit:{scope}:{scope_key}"
                        await r.set(rkey, default)
                    keys = await r.keys("rl:limit:*")

                for key in keys:
                    # key format: rl:limit:<scope>:<scope_key>
                    parts = key.split(":", 3)
                    if len(parts) < 4:
                        continue
                    scope = parts[2]
                    if scope not in ("global", "per_domain"):
                        continue

                    current = await r.get(key)
                    if current is None:
                        continue

                    new_limit = policy.calculate_new_limit(int(current), signals, scope)
                    if new_limit != int(current):
                        await r.set(key, new_limit)
                    LIMIT.labels(scope, parts[3]).set(new_limit)

        except Exception as e:
            print(f"Controller loop error: {e}")

        await asyncio.sleep(5)
