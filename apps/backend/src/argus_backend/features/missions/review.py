"""Operator review: modify (new revision), defer, reopen or reject, with optimistic checks.

Transitions (no other is allowed):
    pending_review --modify--> pending_review (revision n+1, prior revisions kept)

A modify changes something when the envelope or its compiled route differs, so the same
envelope recompiles a route made stale by a zone change (or missing on an older revision).
    pending_review --defer---> deferred --reopen--> pending_review
    pending_review | deferred --reject--> rejected (final)
"""

from typing import Annotated
from uuid import UUID, uuid4

from argus_backend.features.missions.executions import refresh_open
from argus_backend.features.missions.lifecycle import (
    add_revision,
    build_envelope,
    catalog,
    current_approval,
    existing_mission,
    mission_view,
    view_context,
)
from argus_backend.features.missions.models import (
    Mission,
    MissionRevisionRecord,
    MissionStatus,
    ReviewAction,
    ReviewDecision,
    RoutePlan,
)
from argus_backend.features.missions.participants import require_participants
from argus_backend.features.missions.routes import compile_for
from argus_backend.features.missions.schemas import MissionView, ReviewRequest
from argus_backend.features.runs.recording import record_event, require_active_run
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import (
    MissionEnvelope,
    Principal,
    RejectionReason,
    Scope,
    authorization_hash,
    route_hash,
)
from fastapi import Depends, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

Reviewer = Annotated[Principal, Depends(require_scope(Scope.MISSION_REVIEW))]

TRANSITIONS: dict[tuple[MissionStatus, ReviewAction], MissionStatus] = {
    (MissionStatus.PENDING_REVIEW, ReviewAction.MODIFY): MissionStatus.PENDING_REVIEW,
    (MissionStatus.PENDING_REVIEW, ReviewAction.DEFER): MissionStatus.DEFERRED,
    (MissionStatus.PENDING_REVIEW, ReviewAction.REJECT): MissionStatus.REJECTED,
    (MissionStatus.DEFERRED, ReviewAction.REOPEN): MissionStatus.PENDING_REVIEW,
    (MissionStatus.DEFERRED, ReviewAction.REJECT): MissionStatus.REJECTED,
    (MissionStatus.APPROVED, ReviewAction.MODIFY): MissionStatus.PENDING_REVIEW,
    (MissionStatus.APPROVED, ReviewAction.DEFER): MissionStatus.DEFERRED,
    (MissionStatus.APPROVED, ReviewAction.REJECT): MissionStatus.REJECTED,
}
EVENTS = {
    ReviewAction.MODIFY: "MissionRevised",
    ReviewAction.DEFER: "MissionDeferred",
    ReviewAction.REOPEN: "MissionReopened",
    ReviewAction.REJECT: "MissionRejected",
}


def review_mission(
    mission_id: UUID,
    body: ReviewRequest,
    request: Request,
    session: DbSession,
    operator: Reviewer,
) -> MissionView:
    run = require_active_run(session)
    mission = existing_mission(session, mission_id)
    # Serialize the derived execution-state writes below; the guarded update further down
    # still refuses a review whose mission changed after it was loaded.
    lock_for_write(session)
    context = view_context(request)
    # An expired or finished execution may already have returned the mission to approved.
    refresh_open(session, context.now, context.settings, mission_id=mission.mission_id)
    if body.expected_revision != mission.current_revision:
        raise RejectionError(
            409,
            RejectionReason.STALE_REVISION,
            "the mission changed since it was reviewed; reload it",
            expected_revision=body.expected_revision,
            actual_revision=mission.current_revision,
        )
    target = TRANSITIONS.get((mission.status, body.action))
    if target is None:
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            f"cannot {body.action.value} a {mission.status.value} mission",
        )
    if (body.action is ReviewAction.MODIFY) != (body.mission is not None):
        raise RejectionError(
            422, RejectionReason.MALFORMED, "modify requires `mission`; other actions forbid it"
        )

    revision = mission.current_revision
    payload: dict = {"note": body.note, "from_status": mission.status.value}
    if body.action is ReviewAction.MODIFY:
        envelope = build_envelope(body.mission, catalog(request))
        # A modification may narrow to a subset of the run's participants, never add one.
        require_participants(session, run, envelope.uav_ids)
        route = compile_for(envelope, catalog(request))
        current_id = _current_revision_id(session, mission)
        current = session.get(MissionRevisionRecord, current_id)
        current_route = session.get(RoutePlan, current_id)
        if (
            authorization_hash(envelope) == current.authorization_hash
            and current_route is not None
            and current_route.route_hash == route_hash(route)
        ):
            raise RejectionError(
                409, RejectionReason.INVALID_TRANSITION, "the modification changes nothing"
            )
        revision += 1
    elif body.action is ReviewAction.REOPEN:
        # Reopening returns the mission to review toward approval: its UAVs must be eligible.
        current = session.get(MissionRevisionRecord, _current_revision_id(session, mission))
        require_participants(
            session,
            run,
            MissionEnvelope.model_validate_json(current.envelope_json).uav_ids,
            status_code=409,
        )

    # Any review of an approved mission cancels its approval (ADR 0003).
    approval = (
        current_approval(session, mission) if mission.status is MissionStatus.APPROVED else None
    )

    # Optimistic guard: only one of two concurrent reviews of the same state can apply.
    applied = session.execute(
        update(Mission)
        .where(
            Mission.mission_id == mission.mission_id,
            Mission.current_revision == mission.current_revision,
            Mission.status == mission.status,
        )
        .values(current_revision=revision, status=target)
    ).rowcount
    if applied != 1:
        actual = session.scalar(
            select(Mission.current_revision).where(Mission.mission_id == mission.mission_id)
        )
        raise RejectionError(
            409,
            RejectionReason.STALE_REVISION,
            "the mission changed while this review was applied; reload it",
            expected_revision=body.expected_revision,
            actual_revision=actual,
        )
    if approval is not None:
        approval.withdrawn_at = context.now
        payload["withdrawn_approval_id"] = str(approval.approval_id)
    if body.action is ReviewAction.MODIFY:
        record = add_revision(
            session, mission.mission_id, revision, envelope, route, operator.principal_id
        )
        payload["authorization_hash"] = record.authorization_hash
        payload["route_hash"] = route_hash(route)

    session.add(
        ReviewDecision(
            decision_id=uuid4(),
            mission_id=mission.mission_id,
            action=body.action,
            expected_revision=body.expected_revision,
            resulting_revision=revision,
            resulting_status=target,
            principal_id=operator.principal_id,
            note=body.note,
            decided_at=context.now,
        )
    )
    record_event(
        session,
        EVENTS[body.action],
        run_id=run.run_id,
        proposal_id=mission.proposal_id,
        mission_id=mission.mission_id,
        revision=revision,
        principal_id=operator.principal_id,
        payload=payload | {"to_status": target.value},
    )
    session.flush()
    session.refresh(mission)
    return mission_view(session, mission, context)


def _current_revision_id(session: Session, mission: Mission) -> UUID:
    return session.scalars(
        select(MissionRevisionRecord.revision_id).where(
            MissionRevisionRecord.mission_id == mission.mission_id,
            MissionRevisionRecord.revision == mission.current_revision,
        )
    ).one()
