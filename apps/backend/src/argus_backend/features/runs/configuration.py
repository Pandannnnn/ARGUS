"""Configured runs: resolve a profile at run start and keep the immutable snapshot.

The snapshot holds the profile revision and its settings hash, the resolved resources,
scenario and report selection, and the SLAM configuration with every pinned file's hash. It
is written once with the run and never changed: editing the profile later reaches no
earlier run, and changing any resolved choice requires a new run.

``run_participants`` is what Missions reads to enforce the participant set; an unconfigured
(M1-style) run has none, and then no participant restriction applies.
"""

import hashlib
import json
from datetime import datetime
from typing import Any
from uuid import UUID

from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.features.runs.models import RunConfiguration, RunParticipant, RunProfile
from argus_backend.features.runs.profile_schema import ProfileSettings
from argus_backend.features.runs.resolution import refuse, resolve_settings
from argus_backend.infrastructure.rejections import RejectionError
from argus_backend.infrastructure.settings import Settings
from argus_contracts import RejectionReason
from sqlalchemy import select
from sqlalchemy.orm import Session

SNAPSHOT_SCHEMA_VERSION = 1


def resolve_for_run(
    session: Session,
    profile_id: UUID,
    expected_revision: int | None,
    config: Settings,
    zones: ZoneCatalog,
    now: datetime,
) -> dict[str, Any]:
    """The snapshot for a run started from this profile now, or a refusal naming why not."""

    profile = session.get(RunProfile, profile_id)
    if profile is None:
        raise RejectionError(
            422, RejectionReason.UNRESOLVED_REFERENCE, f"run profile {profile_id} does not exist"
        )
    if expected_revision is not None and expected_revision != profile.revision:
        raise RejectionError(
            409,
            RejectionReason.STALE_REVISION,
            f"profile {profile.name!r} changed since it was loaded; reload it",
            expected_revision=expected_revision,
            actual_revision=profile.revision,
        )
    settings = ProfileSettings.model_validate_json(profile.settings_json)
    resolution = resolve_settings(session, settings, config, zones)
    if resolution.resolved is None:
        raise refuse(resolution.problems, f"profile {profile.name!r} does not resolve")
    return {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "profile": {
            "profile_id": str(profile.profile_id),
            "name": profile.name,
            "revision": profile.revision,
            "settings_sha256": profile.settings_sha256,
            "settings": settings.model_dump(mode="json"),
        },
        "resolved_at": now.isoformat(),
        **resolution.resolved,
    }


def snapshot_sha256(snapshot: dict[str, Any]) -> str:
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def store_configuration(
    session: Session, run_id: UUID, snapshot: dict[str, Any], now: datetime
) -> RunConfiguration:
    record = RunConfiguration(
        run_id=run_id,
        profile_id=UUID(snapshot["profile"]["profile_id"]),
        profile_revision=snapshot["profile"]["revision"],
        configuration_json=json.dumps(snapshot, sort_keys=True),
        configuration_sha256=snapshot_sha256(snapshot),
        resolved_at=now,
    )
    session.add(record)
    for participant in snapshot["participants"]:
        session.add(RunParticipant(run_id=run_id, uav_id=participant["uav_id"]))
    session.flush()
    return record


def run_configuration(session: Session, run_id: UUID) -> RunConfiguration | None:
    return session.get(RunConfiguration, run_id)


def run_participants(session: Session, run_id: UUID) -> frozenset[str] | None:
    """The configured run's immutable participant UAV IDs; ``None`` for an unconfigured run."""

    if session.get(RunConfiguration, run_id) is None:
        return None
    return frozenset(
        session.scalars(select(RunParticipant.uav_id).where(RunParticipant.run_id == run_id))
    )
