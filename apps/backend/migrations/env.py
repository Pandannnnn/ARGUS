"""Alembic environment for the backend-owned database."""

from logging.config import fileConfig

from alembic import context
from argus_backend.features.agent import models as _agent  # noqa: F401  (registers tables)
from argus_backend.features.auth import models as _auth  # noqa: F401  (registers tables)
from argus_backend.features.fleet import models as _fleet  # noqa: F401  (registers tables)
from argus_backend.features.missions import models as _missions  # noqa: F401  (registers tables)
from argus_backend.features.reports import models as _reports  # noqa: F401  (registers tables)
from argus_backend.features.runs import models as _runs  # noqa: F401  (registers tables)
from argus_backend.features.spatial_memory import models as _memory  # noqa: F401  (registers tables)
from argus_backend.infrastructure.database import Base, make_engine
from argus_backend.infrastructure.settings import Settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def database_url() -> str:
    return config.attributes.get("database_url") or Settings.from_environment().database_url


def run_migrations_offline() -> None:
    context.configure(url=database_url(), target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(database_url())
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection, target_metadata=target_metadata, render_as_batch=True
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
