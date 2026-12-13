import importlib.util
import os
from typing import Any, Optional

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///booking.db")


def _normalize_db_url(url: str) -> str:
    normalized = url
    if normalized.startswith("postgres://"):
        normalized = "postgresql://" + normalized[len("postgres://") :]
    if normalized.startswith("postgresql://"):
        has_psycopg2 = importlib.util.find_spec("psycopg2") is not None
        has_psycopg3 = importlib.util.find_spec("psycopg") is not None
        if not has_psycopg2 and has_psycopg3:
            normalized = "postgresql+psycopg://" + normalized[len("postgresql://") :]
    return normalized


def is_sqlite(bind: Any = None) -> bool:
    """Return True if the given Engine, Connection, Session, or URL uses SQLite."""
    if bind is None:
        return DATABASE_URL.startswith("sqlite")
    if isinstance(bind, str):
        return bind.startswith("sqlite")
    dialect = getattr(bind, "dialect", None)
    if dialect is not None:
        return dialect.name == "sqlite"
    get_bind = getattr(bind, "get_bind", None)
    if callable(get_bind):
        resolved = get_bind()
        return getattr(getattr(resolved, "dialect", None), "name", None) == "sqlite"
    return False


def create_db_engine(url: Optional[str] = None) -> Engine:
    """Create a SQLAlchemy Engine configured for SQLite (WAL) or PostgreSQL (pool_pre_ping)."""
    target_url = _normalize_db_url(url or DATABASE_URL)
    if target_url.startswith("sqlite"):
        eng = create_engine(
            target_url,
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(eng, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

        return eng

    return create_engine(
        target_url,
        pool_pre_ping=True,
        hide_parameters=True,
    )


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
