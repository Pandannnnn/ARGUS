"""Backend-owned SQLite engine, declarative base and bounded units of work.

One backend process owns central writes. UAV runtimes never open this database.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import DateTime, Engine, MetaData, create_engine, event, text
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UtcDateTime(TypeDecorator[datetime]):
    """Stores aware datetimes as UTC and returns them timezone-aware.

    SQLite has no timezone-aware type, so naive input is rejected rather than guessed.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("naive datetimes cannot be persisted")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


def _configure_sqlite(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=FULL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def make_engine(url: str) -> Engine:
    engine = create_engine(url)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _configure_sqlite)
    return engine


class Database:
    """Owns the engine and session factory for one backend process."""

    def __init__(self, url: str) -> None:
        self.engine = make_engine(url)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def unit_of_work(self) -> Iterator[Session]:
        """One bounded transaction: commits on success, rolls back on any exception."""

        with self._sessions.begin() as session:
            yield session

    def dispose(self) -> None:
        self.engine.dispose()


def lock_for_write(session: Session) -> None:
    """Take the database write lock now, like ``BEGIN IMMEDIATE``.

    Call it first in a unit of work that checks something and then writes based on it:
    a concurrent writer then waits (busy timeout) and sees this one's committed result,
    instead of passing the same check. The no-op UPDATE opens SQLite's write transaction.
    """

    session.execute(text("UPDATE alembic_version SET version_num = version_num WHERE 0"))


def request_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one unit of work per request (commit on success, else rollback)."""

    with request.app.state.database.unit_of_work() as session:
        yield session


# scope="function": commit before the response is sent. With FastAPI's default request scope
# the transaction would commit only after the client already received its success response.
DbSession = Annotated[Session, Depends(request_session, scope="function")]
