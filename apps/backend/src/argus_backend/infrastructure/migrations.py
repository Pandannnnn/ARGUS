"""Alembic migration control. The application checks, but never applies, migrations."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import Engine
from sqlalchemy.engine import URL

MIGRATIONS_DIRECTORY = Path(__file__).resolve().parents[3] / "migrations"
UPGRADE_COMMAND = "uv run --frozen alembic -c apps/backend/alembic.ini upgrade head"


class SchemaVersionError(RuntimeError):
    """The database schema is not at this code's single migration head."""


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIRECTORY))
    config.attributes["database_url"] = url
    return config


def upgrade_to_head(url: str) -> None:
    command.upgrade(alembic_config(url), "head")


def _scripts() -> ScriptDirectory:
    """The migration scripts; reading them needs no database connection."""

    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIRECTORY))
    return ScriptDirectory.from_config(config)


def head_revision() -> str:
    heads = _scripts().get_heads()
    if len(heads) != 1:
        raise SchemaVersionError(f"expected one migration head, found {heads}")
    return heads[0]


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def require_head(engine: Engine) -> None:
    """Refuse to serve a database that is unmigrated, behind, or from unknown code."""

    head = head_revision()
    # Connecting would create an empty SQLite file; report it as uninitialized instead.
    current = None if _sqlite_file_missing(engine.url) else current_revision(engine)
    if current == head:
        return
    if current is None:
        problem = "is not initialized"
    elif _is_known(current):
        problem = f"is at revision {current!r}"
    else:
        problem = f"is at unknown revision {current!r} (newer or foreign code)"
    raise SchemaVersionError(
        f"Database {problem}; this code requires {head!r}. Run: {UPGRADE_COMMAND}"
    )


def _is_known(revision: str) -> bool:
    try:
        return _scripts().get_revision(revision) is not None
    except CommandError:
        return False


def _sqlite_file_missing(url: URL) -> bool:
    path = url.database
    if url.get_backend_name() != "sqlite" or not path or path == ":memory:":
        return False
    return not path.startswith("file:") and not Path(path).exists()
