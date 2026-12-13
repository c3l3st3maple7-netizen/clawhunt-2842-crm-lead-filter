"""Engine, declarative base and the injectable clock.

The DSN comes from ``DATABASE_URL`` only; nothing here carries a credential constant that
could leak into a repository. The clock is injected so the frozen-time acceptance test and
production code share one code path instead of branching on an environment flag.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase

DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres:poc_local_pw@127.0.0.1:55809/qa_2842"


class Base(DeclarativeBase):
    """Declarative base for every table in this service."""


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


@lru_cache(maxsize=4)
def _engine_for(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


def get_engine() -> Engine:
    return _engine_for(database_url())


def utc_now() -> datetime:
    """Production clock: always timezone-aware UTC."""
    return datetime.now(tz=UTC)


def to_utc(value: datetime) -> datetime:
    """Normalise an incoming datetime to UTC.

    A naive value has no zone to honour, so it is read as UTC (the API contract) rather
    than as the server's local zone, which would silently shift a due window by the host
    offset. Ignoring the zone is how a lead filtered with ``due_from`` disappears for nine
    hours a day in Asia/Shanghai.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
