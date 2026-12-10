"""Process configuration read from the environment."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

REPOSITORY_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_DATABASE_PATH = REPOSITORY_ROOT / "data" / "argus.db"
DEFAULT_PRINCIPALS_PATH = REPOSITORY_ROOT / "data" / "principals.json"
DEFAULT_DATA_DIR = REPOSITORY_ROOT / "data"
DEFAULT_ZONES_DIR = REPOSITORY_ROOT / "config" / "zones"
DEFAULT_MONITORS_DIR = REPOSITORY_ROOT / "config" / "monitors"
DEFAULT_SCENES_DIR = REPOSITORY_ROOT / "simulation" / "scenes"
DEFAULT_SLAM_CONFIGS_DIR = REPOSITORY_ROOT / "config" / "slam"


@dataclass(frozen=True)
class Settings:
    database_url: str
    principals_file: Path = DEFAULT_PRINCIPALS_PATH
    """Credential store holding only token hashes (git-ignored ``data/``)."""
    data_dir: Path = DEFAULT_DATA_DIR
    """Root for file-backed run artifacts (git-ignored); artifacts are referenced relative to it."""
    zones_dir: Path = DEFAULT_ZONES_DIR
    """Reviewed zone catalog (one JSON file per zone)."""
    monitors_dir: Path = DEFAULT_MONITORS_DIR
    """Report monitor configs a run profile may select by ID (file stem)."""
    scenes_dir: Path = DEFAULT_SCENES_DIR
    """Versioned flood scene configs a run profile may select by scene ID."""
    slam_configs_dir: Path = DEFAULT_SLAM_CONFIGS_DIR
    """SLAM configuration catalog: pinned files and admission per configuration ID."""
    telemetry_stale_s: float = 5.0
    """A UAV whose last telemetry is older than this (wall-clock seconds) is stale."""
    min_battery_pct: float = 50.0
    """A route is not ready while its UAV reports less battery than this."""
    command_ttl_s: float = 600.0
    """A dispatched command expires this long (wall-clock seconds) after it is issued."""
    ack_timeout_s: float = 30.0
    """A claimed command with no receipt acknowledgement after this long becomes uncertain."""
    report_monitor: Path | None = None
    """Report monitor config (feed, sources, zones, window); unset leaves report polling off."""
    openclaw_url: str = "http://127.0.0.1:18789"
    """OpenClaw gateway base URL (its OpenResponses endpoint is ``/v1/responses``)."""
    openclaw_token: str | None = field(default=None, repr=False)
    """Gateway token; from the environment only, never logged or recorded."""
    openclaw_agent: str = "argus"
    """The dedicated, locked-down OpenClaw agent (config/openclaw/)."""
    openclaw_model: str | None = None
    """Pinned model, sent as ``x-openclaw-model`` and recorded with every call."""
    agent_principal_id: UUID | None = None
    """The agent principal proposals are attributed to; unset (or no token) leaves the agent off."""
    agent_settle_s: float = 30.0
    """New reports wait this long without newer ones before they are analyzed as one batch."""
    agent_timeout_s: float = 120.0
    """Wall-clock limit for one analysis, across all its model turns."""
    agent_max_turns: int = 8
    agent_poll_s: float = 2.0
    """How often the backend checks for settled reports or a manual analysis request."""

    @classmethod
    def from_environment(cls) -> "Settings":
        """``ARGUS_DATABASE_URL`` and ``ARGUS_PRINCIPALS_FILE``, defaulting under ``data/``."""

        return cls(
            database_url=os.environ.get("ARGUS_DATABASE_URL")
            or f"sqlite:///{DEFAULT_DATABASE_PATH}",
            # Relative paths are anchored at the repository root, so the backend and
            # `argus-admin` use the same store whatever directory they start from.
            principals_file=REPOSITORY_ROOT
            / Path(os.environ.get("ARGUS_PRINCIPALS_FILE") or DEFAULT_PRINCIPALS_PATH).expanduser(),
            data_dir=REPOSITORY_ROOT
            / Path(os.environ.get("ARGUS_DATA_DIR") or DEFAULT_DATA_DIR).expanduser(),
            zones_dir=REPOSITORY_ROOT
            / Path(os.environ.get("ARGUS_ZONES_DIR") or DEFAULT_ZONES_DIR).expanduser(),
            monitors_dir=REPOSITORY_ROOT
            / Path(os.environ.get("ARGUS_MONITORS_DIR") or DEFAULT_MONITORS_DIR).expanduser(),
            scenes_dir=REPOSITORY_ROOT
            / Path(os.environ.get("ARGUS_SCENES_DIR") or DEFAULT_SCENES_DIR).expanduser(),
            slam_configs_dir=REPOSITORY_ROOT
            / Path(
                os.environ.get("ARGUS_SLAM_CONFIGS_DIR") or DEFAULT_SLAM_CONFIGS_DIR
            ).expanduser(),
            telemetry_stale_s=float(os.environ.get("ARGUS_TELEMETRY_STALE_S") or 5.0),
            min_battery_pct=float(os.environ.get("ARGUS_MIN_BATTERY_PCT") or 50.0),
            command_ttl_s=float(os.environ.get("ARGUS_COMMAND_TTL_S") or 600.0),
            ack_timeout_s=float(os.environ.get("ARGUS_ACK_TIMEOUT_S") or 30.0),
            openclaw_url=os.environ.get("ARGUS_OPENCLAW_URL") or "http://127.0.0.1:18789",
            openclaw_token=os.environ.get("ARGUS_OPENCLAW_TOKEN") or None,
            openclaw_agent=os.environ.get("ARGUS_OPENCLAW_AGENT") or "argus",
            openclaw_model=os.environ.get("ARGUS_OPENCLAW_MODEL") or None,
            agent_principal_id=(
                UUID(principal)
                if (principal := os.environ.get("ARGUS_AGENT_PRINCIPAL_ID"))
                else None
            ),
            agent_settle_s=float(os.environ.get("ARGUS_AGENT_SETTLE_S") or 30.0),
            agent_timeout_s=float(os.environ.get("ARGUS_AGENT_TIMEOUT_S") or 120.0),
            agent_max_turns=int(os.environ.get("ARGUS_AGENT_MAX_TURNS") or 8),
            report_monitor=(
                REPOSITORY_ROOT / Path(monitor).expanduser()
                if (monitor := os.environ.get("ARGUS_REPORT_MONITOR"))
                else None
            ),
        )


def repository_relative(path: Path) -> str:
    """``path`` relative to the repository root when it lies inside it (as recorded in runs)."""

    try:
        return path.resolve().relative_to(REPOSITORY_ROOT).as_posix()
    except ValueError:
        return str(path)
