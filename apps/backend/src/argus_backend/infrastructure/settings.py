"""Process configuration read from the environment."""

import os
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_DATABASE_PATH = REPOSITORY_ROOT / "data" / "argus.db"


@dataclass(frozen=True)
class Settings:
    database_url: str

    @classmethod
    def from_environment(cls) -> "Settings":
        """``ARGUS_DATABASE_URL`` or the git-ignored ``data/argus.db``."""

        return cls(
            database_url=os.environ.get("ARGUS_DATABASE_URL")
            or f"sqlite:///{DEFAULT_DATABASE_PATH}"
        )
