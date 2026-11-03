from pathlib import Path

import pytest
from argus_backend.infrastructure.migrations import upgrade_to_head
from argus_backend.infrastructure.settings import Settings


@pytest.fixture
def database_url(tmp_path: Path) -> str:
    """A new, empty temporary SQLite database."""

    return f"sqlite:///{tmp_path / 'argus.db'}"


@pytest.fixture
def migrated_url(database_url: str) -> str:
    upgrade_to_head(database_url)
    return database_url


@pytest.fixture
def settings(migrated_url: str) -> Settings:
    return Settings(database_url=migrated_url)
