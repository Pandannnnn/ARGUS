"""Configuration and version snapshot recorded when a run starts (no secrets)."""

import json
import platform
import subprocess
from importlib import metadata
from typing import Any

from argus_backend.infrastructure.migrations import head_revision
from argus_backend.infrastructure.settings import REPOSITORY_ROOT, Settings
from sqlalchemy.engine import make_url

PACKAGES = ("argus-backend", "argus-contracts", "fastapi", "pydantic", "sqlalchemy", "alembic")
SIMULATION_PINS = REPOSITORY_ROOT / "dependencies" / "simulation-candidate.json"


def _git(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args], cwd=REPOSITORY_ROOT, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def build_manifest(settings: Settings) -> dict[str, Any]:
    status = _git("status", "--porcelain", "--untracked-files=no")
    versions = {}
    for package in PACKAGES:
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    try:
        pins = json.loads(SIMULATION_PINS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pins = None
    return {
        "git": {
            "commit": _git("rev-parse", "HEAD"),
            "dirty": bool(status) if status is not None else None,
        },
        "python": platform.python_version(),
        "packages": versions,
        "schema_revision": head_revision(),
        "settings": {
            "database_url": make_url(settings.database_url).render_as_string(hide_password=True),
            "principals_file": str(settings.principals_file),
            "data_dir": str(settings.data_dir),
        },
        "simulation_pins": pins,
    }
