"""Operator approval of one exact revision and authorization hash. Approval never dispatches."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from argus_backend.features.missions.lifecycle import (
    current_revision_record,
    existing_mission,
    mission_view,
    view_context,
)
from argus_backend.features.missions.models import Approval, MissionStatus, RoutePlan
from argus_backend.features.missions.schemas import ApproveRequest, MissionView
from argus_backend.features.runs.recording import record_event, require_active_run
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import Principal, RejectionReason, Scope
from fastapi import Depends, Request

Approver = Annotated[Principal, Depends(require_scope(Scope.MISSION_APPROVE))]


def approve_mission(
    mission_id: UUID,
    body: ApproveRequest,
    request: Request,
    session: DbSession,
    operator: Approver,
) -> MissionView:
    lock_for_write(session)
    run = require_active_run(session)
    mission = existing_mission(session, mission_id)
    if body.expected_revision != mission.current_revision:
        raise RejectionError(
            409,
            RejectionReason.STALE_REVISION,
            "the mission changed since it was reviewed; reload it",
            expected_revision=body.expected_revision,
            actual_revision=mission.current_revision,
        )
    if mission.status is not MissionStatus.PENDING_REVIEW:
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            f"only a mission pending review can be approved; this one is {mission.status.value}",
        )
    revision = current_revision_record(session, mission)
    if body.authorization_hash != revision.authorization_hash:
        raise RejectionError(
            409,
            RejectionReason.HASH_MISMATCH,
            f"revision {revision.revision} has authorization hash {revision.authorization_hash}",
        )
    approval = Approval(
        approval_id=uuid4(),
        mission_id=mission.mission_id,
        revision=revision.revision,
        authorization_hash=revision.authorization_hash,
        operator_principal_id=operator.principal_id,
        approved_at=datetime.now(UTC),
    )
    session.add(approval)
    mission.status = MissionStatus.APPROVED
    plan = session.get(RoutePlan, revision.revision_id)
    record_event(
        session,
        "MissionApproved",
        run_id=run.run_id,
        proposal_id=mission.proposal_id,
        mission_id=mission.mission_id,
        revision=revision.revision,
        approval_id=approval.approval_id,
        principal_id=operator.principal_id,
        payload={
            "authorization_hash": revision.authorization_hash,
            "route_hash": plan.route_hash if plan else None,
            "note": body.note,
        },
    )
    session.flush()
    return mission_view(session, mission, view_context(request))
