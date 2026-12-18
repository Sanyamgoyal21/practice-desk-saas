"""Database engine/session setup. Works with PostgreSQL (production) and SQLite (local/tests)."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def normalize_url(url: str) -> str:
    """Accept common hosted-Postgres URL forms (Supabase, Neon, Render, Heroku-style).

    * postgres:// or postgresql://  -> postgresql+psycopg:// (the driver we ship is psycopg 3)
    * drops Prisma-only query flags (pgbouncer=, connection_limit=, pool_timeout=) that libpq rejects
    """
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    url = url.strip().strip('"').strip("'")
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    if url.startswith("postgresql+psycopg://"):
        parts = urlsplit(url)
        q = [(k, v) for k, v in parse_qsl(parts.query) if k not in ("pgbouncer", "connection_limit", "pool_timeout")]
        url = urlunsplit(parts._replace(query=urlencode(q)))
    return url


def _make_engine(url: str):
    url = normalize_url(url)
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

        return engine
    s = get_settings()
    # prepare_threshold=None: no server-side prepared statements, so PgBouncer/Supabase transaction-mode
    # poolers (port 6543) work. Harmless on a direct connection.
    return create_engine(
        url, pool_pre_ping=True, pool_size=s.db_pool_size, max_overflow=s.db_max_overflow,
        connect_args={"prepare_threshold": None},
    )


engine = _make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def reset_engine(url: str) -> None:
    """Used by tests to point the app at a fresh database."""
    global engine
    engine.dispose()
    engine = _make_engine(url)
    SessionLocal.configure(bind=engine)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
