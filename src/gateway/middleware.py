"""
Rate limiting middleware backed by Redis.

Uses a fixed-window counter per scope key:
  key:  rl:<scope>:<scope_key>
  value: INCR (atomic)
  TTL:  set on first write = window_secs

Adaptive mode: when RATE_LIMIT_STRATEGY=adaptive the effective
limit for global/per_domain scopes is read from Redis key
  rl:limit:<scope>:<scope_key>
(with a DB fallback to RateLimitState if not yet seeded in Redis).
Static scopes (per_ip, per_user) always use the YAML defaults.
"""

import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import redis
import yaml
from fastapi import HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

RATE_LIMIT_STRATEGY = os.getenv("RATE_LIMIT_STRATEGY", "static")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
_CONFIG_PATH = Path("config/rate_limit_defaults.yaml")

with open(_CONFIG_PATH, "r") as f:
    RATE_LIMIT_CONFIG: Dict[str, Any] = yaml.safe_load(f)

_redis: Optional[redis.Redis] = None
_auth_rl_lock = threading.Lock()
_auth_rl_mem: Dict[str, List[float]] = {}


def reset_auth_rate_limits() -> None:
    """Clear in-memory auth rate limit counters (useful in isolated tests)."""
    with _auth_rl_lock:
        _auth_rl_mem.clear()


def enforce_auth_rate_limit(
    request: Request,
    action: str,
    max_attempts: int = 20,
    window_secs: int = 60,
) -> None:
    """
    Rate-limit auth endpoints per IP and action using Redis, with an in-memory
    sliding-window fallback when Redis is unavailable.
    """
    ip_addr = request.client.host if request.client else "127.0.0.1"
    redis_key = f"rl:auth:{action}:{ip_addr}"

    try:
        r = _get_redis()
        pipe = r.pipeline()
        pipe.incr(redis_key)
        pipe.ttl(redis_key)
        count, ttl = pipe.execute()
        if ttl < 0:
            r.expire(redis_key, window_secs)
        if count > max_attempts:
            raise HTTPException(
                status_code=429,
                detail=f"Too many {action} attempts. Please try again later.",
            )
        return
    except HTTPException:
        raise
    except Exception:
        pass

    now = time.time()
    mem_key = f"{action}:{ip_addr}"
    with _auth_rl_lock:
        timestamps = [t for t in _auth_rl_mem.get(mem_key, []) if now - t < window_secs]
        timestamps.append(now)
        _auth_rl_mem[mem_key] = timestamps
        count = len(timestamps)

    if count > max_attempts:
        raise HTTPException(
            status_code=429,
            detail=f"Too many {action} attempts. Please try again later.",
        )


def _get_redis() -> redis.Redis:
    global _redis
    if _redis is None:
        _redis = redis.from_url(
            REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
    return _redis


def get_rate_limit_config() -> Dict[str, Any]:
    """Return a clean snapshot of the current rate-limit config and strategy."""
    return {
        "strategy": RATE_LIMIT_STRATEGY,
        "window_secs": int(RATE_LIMIT_CONFIG.get("window_secs", 60)),
        "limits": dict(RATE_LIMIT_CONFIG.get("limits", {})),
    }


def update_rate_limit_config(
    window_secs: Optional[int] = None,
    limits: Optional[Dict[str, int]] = None,
    strategy: Optional[str] = None,
) -> Dict[str, Any]:
    """Update in-memory config, persist YAML defaults, and sync strategy to Redis."""
    global RATE_LIMIT_STRATEGY

    if window_secs is not None:
        RATE_LIMIT_CONFIG["window_secs"] = int(window_secs)

    if limits:
        current_limits = dict(RATE_LIMIT_CONFIG.get("limits", {}))
        for k, v in limits.items():
            if v is not None and int(v) >= 1:
                current_limits[k] = int(v)
        RATE_LIMIT_CONFIG["limits"] = current_limits

    if strategy in ("static", "adaptive"):
        RATE_LIMIT_STRATEGY = strategy
        os.environ["RATE_LIMIT_STRATEGY"] = strategy

    with open(_CONFIG_PATH, "w") as f:
        yaml.safe_dump(RATE_LIMIT_CONFIG, f, sort_keys=False)

    # Best-effort sync to Redis for controller visibility
    try:
        r = _get_redis()
        r.set("rl:config:strategy", RATE_LIMIT_STRATEGY)
        if RATE_LIMIT_STRATEGY == "adaptive":
            for scope in ("global", "per_domain"):
                if scope in RATE_LIMIT_CONFIG.get("limits", {}):
                    scope_key = "global" if scope == "global" else "*"
                    r.setnx(f"rl:limit:{scope}:{scope_key}", RATE_LIMIT_CONFIG["limits"][scope])
    except Exception:
        pass

    return get_rate_limit_config()


def _get_effective_limit(
    scope: str,
    scope_key: str,
    default_limit: int,
    db: Optional[Session] = None,
) -> int:
    strategy = RATE_LIMIT_STRATEGY
    if strategy == "adaptive" and scope in ("global", "per_domain"):
        try:
            stored = _get_redis().get(f"rl:limit:{scope}:{scope_key}")
            if stored is not None:
                return int(stored)
        except Exception:
            pass

        # Fallback to DB RateLimitState if present
        if db is not None:
            try:
                from src.data.models import RateLimitState

                row = (
                    db.query(RateLimitState)
                    .filter(
                        RateLimitState.scope == scope,
                        RateLimitState.scope_key == scope_key,
                    )
                    .first()
                )
                if row is not None and row.current_limit is not None:
                    return int(row.current_limit)
            except SQLAlchemyError:
                db.rollback()
    return default_limit


from src.gateway.metrics import LIMIT, REJECTED


def enforce_rate_limit(
    scope: str,
    scope_key: str,
    limit: int,
    window_secs: int,
    db: Optional[Session] = None,
    domain: Optional[str] = None,
):
    """
    Atomically increment the counter for this scope/key window.
    Raises HTTP 429 if the limit is exceeded.
    """
    effective_limit = _get_effective_limit(scope, scope_key, limit, db=db)
    LIMIT.labels(scope, scope_key if scope in {"global", "per_domain"} else "*").set(effective_limit)
    redis_key = f"rl:{scope}:{scope_key}"

    pipe = _get_redis().pipeline()
    pipe.incr(redis_key)
    pipe.ttl(redis_key)
    count, ttl = pipe.execute()

    if ttl < 0:
        _get_redis().expire(redis_key, window_secs)

    if count > effective_limit:
        REJECTED.labels(scope, domain or "all").inc()
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded for {scope}",
        )


def rate_limiter(
    request: Request,
    db: Session,
    domain: Optional[str] = None,
    user_id_override: Optional[str] = None,
):
    window_secs = int(RATE_LIMIT_CONFIG.get("window_secs", 60))
    limits = RATE_LIMIT_CONFIG.get("limits", {})

    user_id = user_id_override or request.headers.get("X-User-Id", "anonymous")
    ip_addr = request.client.host if request.client else "127.0.0.1"

    enforce_rate_limit("global", "global", int(limits.get("global", 1000)), window_secs, db=db, domain=domain)
    enforce_rate_limit("per_ip", ip_addr, int(limits.get("per_ip", 50)), window_secs, db=db, domain=domain)
    enforce_rate_limit("per_user", user_id, int(limits.get("per_user", 5)), window_secs, db=db, domain=domain)

    if domain:
        enforce_rate_limit("per_domain", domain, int(limits.get("per_domain", 200)), window_secs, db=db, domain=domain)
