"""
Authentication, password hashing, JWT token handling, SSE tickets, and RBAC dependencies.

Uses Python standard library only (hashlib.pbkdf2_hmac + hmac + secrets)
so no external cryptography/JWT packages are required.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from datetime import timedelta
from typing import Any, Callable, Dict, Optional, Tuple

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

_DEV_DEFAULT_JWT_SECRET = "dev-insecure-booking-middleware-secret-change-in-prod"
JWT_SECRET = os.getenv("JWT_SECRET", _DEV_DEFAULT_JWT_SECRET)
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRY_SECS = int(
    os.getenv("ACCESS_TOKEN_EXPIRY_SECS", os.getenv("JWT_EXPIRY_SECS", "1800"))
)  # 30 min
REFRESH_TOKEN_EXPIRY_SECS = int(os.getenv("REFRESH_TOKEN_EXPIRY_SECS", str(7 * 86400)))  # 7 days
PBKDF2_ITERATIONS = 100_000

_session_factory: Optional[Callable[[], Session]] = None
_domain_locks_guard = threading.Lock()
_domain_locks: Dict[str, threading.Lock] = {}

_ephemeral_lock = threading.Lock()
_mem_refresh_jtis: Dict[str, Tuple[str, float]] = {}
_mem_sse_tickets: Dict[str, Tuple[str, float]] = {}


def validate_jwt_configuration() -> str:
    """Return active JWT secret; fail fast in production if unset or using dev default."""
    env = (os.getenv("APP_ENV") or os.getenv("ENV") or "development").strip().lower()
    env_secret = os.getenv("JWT_SECRET")
    effective = env_secret if env_secret is not None else JWT_SECRET

    if env in ("production", "prod"):
        if not effective or effective == _DEV_DEFAULT_JWT_SECRET:
            raise RuntimeError(
                "JWT_SECRET must be set to a strong non-default value when APP_ENV/ENV is production"
            )
    return effective or _DEV_DEFAULT_JWT_SECRET


def get_domain_lock(domain: str) -> threading.Lock:
    """Return a per-domain mutex serializing SQLite check-and-reserve transactions."""
    with _domain_locks_guard:
        lock = _domain_locks.get(domain)
        if lock is None:
            lock = threading.Lock()
            _domain_locks[domain] = lock
        return lock


def set_session_factory(factory: Callable[[], Session]) -> None:
    """Register the SQLAlchemy SessionLocal factory for gateway dependencies."""
    global _session_factory
    _session_factory = factory


def get_db():
    """FastAPI database session dependency shared across api.py, auth.py, and routers_v1.py."""
    if _session_factory is None:
        from src.gateway.api import SessionLocal
        factory = SessionLocal
    else:
        factory = _session_factory
    db = factory()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(plain_password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        scheme, iter_str, salt_hex, hash_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except Exception:
        return False

    dk = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(dk, expected)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode((segment + padding).encode("ascii"))


def _sign_jwt(payload: Dict[str, Any]) -> str:
    secret = validate_jwt_configuration()
    header = {"alg": JWT_ALGORITHM, "typ": "JWT"}
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True, default=str).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Create a short-lived HMAC-SHA256 signed JWT access token."""
    now = int(time.time())
    ttl = int(expires_delta.total_seconds()) if expires_delta is not None else ACCESS_TOKEN_EXPIRY_SECS
    payload = {
        **data,
        "type": data.get("type", "access"),
        "iat": now,
        "exp": now + ttl,
    }
    return _sign_jwt(payload)


def _try_redis():
    try:
        from src.gateway.middleware import _get_redis

        r = _get_redis()
        r.ping()
        return r
    except Exception:
        return None


def _store_ephemeral(redis_key: str, mem_store: Dict[str, Tuple[str, float]], mem_key: str, value: str, ttl_secs: int) -> None:
    r = _try_redis()
    if r is not None:
        try:
            r.setex(redis_key, ttl_secs, value)
            return
        except Exception:
            pass
    with _ephemeral_lock:
        now = time.time()
        expired = [k for k, (_, exp) in mem_store.items() if exp <= now]
        for k in expired:
            mem_store.pop(k, None)
        mem_store[mem_key] = (value, now + ttl_secs)


def _consume_ephemeral(redis_key: str, mem_store: Dict[str, Tuple[str, float]], mem_key: str) -> Optional[str]:
    r = _try_redis()
    if r is not None:
        try:
            pipe = r.pipeline()
            pipe.get(redis_key)
            pipe.delete(redis_key)
            val, _ = pipe.execute()
            if val is not None:
                return str(val)
        except Exception:
            pass
    with _ephemeral_lock:
        entry = mem_store.pop(mem_key, None)
        if not entry:
            return None
        val, exp = entry
        if time.time() >= exp:
            return None
        return val


def create_refresh_token(user_id: str, role: str, expires_delta: Optional[timedelta] = None) -> str:
    """Create a rotating single-use refresh token whose jti is tracked in Redis (or memory fallback)."""
    now = int(time.time())
    ttl = int(expires_delta.total_seconds()) if expires_delta is not None else REFRESH_TOKEN_EXPIRY_SECS
    jti = secrets.token_urlsafe(24)
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "refresh",
        "jti": jti,
        "iat": now,
        "exp": now + ttl,
    }
    token = _sign_jwt(payload)
    _store_ephemeral(f"refresh_jti:{jti}", _mem_refresh_jtis, jti, str(user_id), ttl)
    return token


def decode_token(token: str) -> Dict[str, Any]:
    """Verify signature & expiry and return the decoded JWT payload."""
    secret = validate_jwt_configuration()
    if not token or token.count(".") != 2:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    header_b64, payload_b64, sig_b64 = token.split(".", 2)
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()

    try:
        provided_sig = _b64url_decode(sig_b64)
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if header.get("alg") != JWT_ALGORITHM or not hmac.compare_digest(provided_sig, expected_sig):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token signature",
            headers={"WWW-Authenticate": "Bearer"},
        )

    exp = payload.get("exp")
    if exp is None or int(time.time()) >= int(exp):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


def rotate_refresh_token(
    refresh_token: str,
    db: Session,
    require_role: Optional[str] = None,
):
    """Validate & atomically consume a refresh token, issuing a new access + refresh token pair."""
    from src.data.models import User

    payload = decode_token(refresh_token)
    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type for refresh",
        )

    jti = payload.get("jti")
    sub = payload.get("sub")
    if not jti or not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed refresh token",
        )

    stored_uid = _consume_ephemeral(f"refresh_jti:{jti}", _mem_refresh_jtis, str(jti))
    if not stored_uid or stored_uid != str(sub):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked or already used",
        )

    try:
        user_uuid = uuid.UUID(str(sub))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identifier in refresh token",
        )

    user = db.query(User).filter(User.id == user_uuid).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account not found")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is disabled")
    if require_role and user.role != require_role:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator privileges required")

    new_access = create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})
    new_refresh = create_refresh_token(str(user.id), user.role)
    return user, new_access, new_refresh


def create_sse_ticket(user_id: str, ttl_secs: int = 60) -> str:
    """Issue a short-lived single-use SSE stream ticket so JWTs never appear in URLs."""
    ticket = secrets.token_urlsafe(24)
    _store_ephemeral(f"sse_ticket:{ticket}", _mem_sse_tickets, ticket, str(user_id), ttl_secs)
    return ticket


def consume_sse_ticket(ticket: Optional[str]) -> str:
    """Atomically validate and consume a single-use SSE ticket, returning user_id."""
    if not ticket or not ticket.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing SSE stream ticket",
        )
    cleaned = ticket.strip()
    user_id = _consume_ephemeral(f"sse_ticket:{cleaned}", _mem_sse_tickets, cleaned)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or already used SSE stream ticket",
        )
    return user_id


def _extract_bearer_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    return None


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
):
    """Require a valid Bearer access JWT and return the active User ORM instance."""
    from src.data.models import User

    raw_token = _extract_bearer_token(request)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(raw_token)
    if payload.get("type") == "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token cannot be used as an access token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    sub = payload.get("sub")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_uuid = uuid.UUID(str(sub))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identifier in token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == user_uuid).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )
    return user


def get_optional_user(
    request: Request,
    db: Session = Depends(get_db),
):
    """Return the authenticated User if a Bearer token is supplied, otherwise None."""
    raw_token = _extract_bearer_token(request)
    if not raw_token:
        return None
    return get_current_user(request=request, db=db)


def require_admin(current_user=Depends(get_current_user)):
    """RBAC dependency requiring role == 'admin'."""
    if getattr(current_user, "role", None) != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required",
        )
    return current_user


def seed_default_users(db: Session) -> None:
    """Seed default admin and demo customer accounts if they do not already exist."""
    from src.data.models import User

    defaults = [
        {
            "email": "admin@adaptivebooking.io",
            "name": "Platform Admin",
            "password": os.getenv("DEFAULT_ADMIN_PASSWORD", "Admin@1234"),
            "role": "admin",
        },
        {
            "email": "customer@adaptivebooking.io",
            "name": "Demo Customer",
            "password": os.getenv("DEFAULT_CUSTOMER_PASSWORD", "Customer@1234"),
            "role": "customer",
        },
    ]

    created = False
    for entry in defaults:
        existing = db.query(User).filter(User.email == entry["email"]).first()
        if not existing:
            db.add(
                User(
                    email=entry["email"],
                    name=entry["name"],
                    password_hash=hash_password(entry["password"]),
                    role=entry["role"],
                    is_active=True,
                )
            )
            created = True

    if created:
        db.commit()
