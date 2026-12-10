"""Configured-run participant eligibility (ADR 0023). Missions owns this enforcement.

In a configured run only the UAVs of its immutable participant set may be named by a
mission, whatever their registration, zone permission, health or availability. A mission may
use a subset. Using another UAV requires a new run; neither membership nor operator approval
overrides this, and membership alone never authorizes a flight.

Every mission resource path calls ``require_participants`` against the active run: proposal
and manual creation, review modification and reopening, approval and dispatch. A future
adaptation path must call it too. An unconfigured (M1-style) run has no participant set, and
then nothing changes.
"""

from collections.abc import Iterable

from argus_backend.features.runs.configuration import run_participants
from argus_backend.features.runs.models import Run
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import RejectionReason
from sqlalchemy.orm import Session


def require_participants(
    session: Session, run: Run, uav_ids: Iterable[str], *, status_code: int = 422
) -> None:
    allowed = run_participants(session, run.run_id)
    if allowed is None:
        return
    outside = sorted(set(uav_ids) - allowed)
    if outside:
        raise RejectionError(
            status_code,
            RejectionReason.NOT_RUN_PARTICIPANT,
            f"{', '.join(outside)} {'is' if len(outside) == 1 else 'are'} not in the participant "
            f"set of configured run {run.run_id} ({', '.join(sorted(allowed))}); "
            "using another UAV requires a new run",
        )
