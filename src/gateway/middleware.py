"""
Rate limiting middleware backed by Redis.

Uses a fixed-window counter per scope key:
  key:  rl:<scope>:<scope_key>
  value: INCR (atomic)
  TTL:  set on first write = window_secs

This replaces the SQLite RateLimitState upsert approach.
The RateLimitState table is kept for the adaptive controller
(it still reads/writes current_limit there), but usage counters
live entirely in Redis.

Adaptive mode: when RATE_LIMIT_STRATEGY=adaptive the effective
limit for global/per_domain scopes is read from Redis key
  rl:limit:<scope>:<scope_key>
which the controller loop writes.  Static scopes (per_ip, per_user)
always use the YAML defaults.
"""

import os
from datetime import datetime, timezone
from typing import Optional

import redis
import yaml
from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

RATE_LIMIT_STRATEGY = os.getenv("RATE_LIMIT_STRATEGY", "static")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

with open("config/rate_limit_defaults.yaml") as f:
    RATE_LIMIT_CONFIG = yaml.safe_load(f)

# Sync Redis client — rate limiter is called from sync FastAPI handlers
# Lazy init: created on first use so startup doesn't fail if Redis is briefly unavailable
_redis: Optional[redis.Redis] = None

def _get_redis() -> redis.Redis:
    global _redis
    if _redis is None:
        _redis = redis.from_url(REDIS_URL, decode_responses=True)
    return _redis


def _get_effective_limit(scope: str, scope_key: str, default_limit: int) -> int:
    """
    In adaptive mode, the controller may have written a tighter/looser limit
    into Redis.  Fall back to the YAML default if the key doesn't exist yet.
    """
    if RATE_LIMIT_STRATEGY == "adaptive" and scope in ("global", "per_domain"):
        stored = _get_redis().get(f"rl:limit:{scope}:{scope_key}")
        if stored is not None:
            return int(stored)
    return default_limit


def enforce_rate_limit(session: Session, scope: str, scope_key: str,
                       limit: int, window_secs: int):
    """
    Atomically increment the counter for this scope/key window.
    Raises HTTP 429 if the limit is exceeded.

    `session` is accepted for API compatibility with the old SQLite
    implementation but is not used here.
    """
    effective_limit = _get_effective_limit(scope, scope_key, limit)
    redis_key = f"rl:{scope}:{scope_key}"

    pipe = _get_redis().pipeline()
    pipe.incr(redis_key)
    pipe.ttl(redis_key)
    count, ttl = pipe.execute()

    if ttl < 0:
        _get_redis().expire(redis_key, window_secs)

    if count > effective_limit:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded for {scope}"
        )


def rate_limiter(request: Request, db: Session, domain: Optional[str] = None):
    window_secs = RATE_LIMIT_CONFIG["window_secs"]
    limits      = RATE_LIMIT_CONFIG["limits"]

    user_id  = request.headers.get("X-User-Id", "anonymous")
    ip_addr  = request.client.host if request.client else "127.0.0.1"

    enforce_rate_limit(db, "global",     "global",  limits.get("global",     1000), window_secs)
    enforce_rate_limit(db, "per_ip",     ip_addr,   limits.get("per_ip",       50), window_secs)
    enforce_rate_limit(db, "per_user",   user_id,   limits.get("per_user",      5), window_secs)

    if domain:
        enforce_rate_limit(db, "per_domain", domain, limits.get("per_domain", 200), window_secs)
