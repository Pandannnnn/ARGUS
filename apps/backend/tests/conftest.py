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
def principals_file(tmp_path: Path) -> Path:
    """A temporary credential store; tests never touch the real ``data/principals.json``."""

    return tmp_path / "principals.json"


@pytest.fixture
def settings(migrated_url: str, principals_file: Path, tmp_path: Path) -> Settings:
    return Settings(
        database_url=migrated_url,
        principals_file=principals_file,
        data_dir=tmp_path / "data",
    )
