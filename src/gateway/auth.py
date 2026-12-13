"""
Authentication, password hashing, JWT token handling, and RBAC dependencies.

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
from typing import Any, Callable, Dict, Optional

from fastapi import Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

JWT_SECRET = os.getenv("JWT_SECRET", "dev-insecure-booking-middleware-secret-change-in-prod")
JWT_ALGORITHM = "HS256"
DEFAULT_TOKEN_EXPIRY_SECS = int(os.getenv("JWT_EXPIRY_SECS", "86400"))  # 24h
PBKDF2_ITERATIONS = 100_000

_session_factory: Optional[Callable[[], Session]] = None
_domain_locks_guard = threading.Lock()
_domain_locks: Dict[str, threading.Lock] = {}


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


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Create an HMAC-SHA256 signed JWT access token."""
    now = int(time.time())
    ttl = int(expires_delta.total_seconds()) if expires_delta is not None else DEFAULT_TOKEN_EXPIRY_SECS

    header = {"alg": JWT_ALGORITHM, "typ": "JWT"}
    payload = {
        **data,
        "iat": now,
        "exp": now + ttl,
    }

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True, default=str).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def decode_token(token: str) -> Dict[str, Any]:
    """Verify signature & expiry and return the decoded JWT payload."""
    if not token or token.count(".") != 2:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    header_b64, payload_b64, sig_b64 = token.split(".", 2)
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()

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


def _extract_bearer_token(request: Request, query_token: Optional[str] = None) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    if query_token:
        return query_token.strip()
    return None


def get_current_user(
    request: Request,
    token: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Require a valid JWT and return the active User ORM instance."""
    from src.data.models import User

    raw_token = _extract_bearer_token(request, token)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(raw_token)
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
    token: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Return the authenticated User if a Bearer token is supplied, otherwise None."""
    raw_token = _extract_bearer_token(request, token)
    if not raw_token:
        return None
    return get_current_user(request=request, token=raw_token, db=db)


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
