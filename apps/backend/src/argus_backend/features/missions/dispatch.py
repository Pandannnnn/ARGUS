"""Operator dispatch: recheck authorization and current conditions, then persist one execution.

The execution ID, command and UAV slot are committed together before any executor can claim
the command. A failed check creates nothing.
"""

from datetime import timedelta
from typing import Annotated
from uuid import UUID, uuid4

from argus_backend.features.fleet.registry import assign_execution
from argus_backend.features.missions.executions import refresh_open
from argus_backend.features.missions.lifecycle import (
    current_approval,
    current_revision_record,
    evaluate_readiness,
    existing_mission,
    mission_view,
    view_context,
)
from argus_backend.features.missions.models import (
    Execution,
    MissionStatus,
    RoutePlan,
)
from argus_backend.features.missions.participants import require_participants
from argus_backend.features.missions.schemas import DispatchRequest, MissionView
from argus_backend.features.runs.recording import record_event, require_active_run
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import (
    CompiledRoute,
    ExecutionCommand,
    ExecutionState,
    MissionEnvelope,
    Principal,
    RejectionReason,
    Scope,
    TaskClass,
    TaskPlan,
)
from fastapi import Depends, Request

Dispatcher = Annotated[Principal, Depends(require_scope(Scope.MISSION_APPROVE))]


def dispatch_mission(
    mission_id: UUID,
    body: DispatchRequest,
    request: Request,
    session: DbSession,
    operator: Dispatcher,
) -> MissionView:
    lock_for_write(session)
    run = require_active_run(session)
    context = view_context(request)
    settings = request.app.state.settings
    mission = existing_mission(session, mission_id)
    open_executions = refresh_open(session, context.now, settings, mission_id=mission.mission_id)
    if body.expected_revision != mission.current_revision:
        raise RejectionError(
            409,
            RejectionReason.STALE_REVISION,
            "the mission changed since it was reviewed; reload it",
            expected_revision=body.expected_revision,
            actual_revision=mission.current_revision,
        )
    if open_executions:
        current = open_executions[-1]
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            f"execution {current.execution_id} is already {current.state.value}",
        )
    if mission.status is not MissionStatus.APPROVED:
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            f"only an approved mission can be dispatched; this one is {mission.status.value}",
        )
    approval = current_approval(session, mission)
    revision = current_revision_record(session, mission)
    if approval is None or approval.authorization_hash != revision.authorization_hash:
        raise RejectionError(
            409, RejectionReason.INVALID_TRANSITION, "the current revision has no approval"
        )
    plan = session.get(RoutePlan, revision.revision_id)
    envelope = MissionEnvelope.model_validate_json(revision.envelope_json)
    route = CompiledRoute.model_validate_json(plan.route_json) if plan else None
    # Recheck at dispatch: only the active configured run's participants may fly.
    require_participants(session, run, envelope.uav_ids, status_code=409)
    readiness = evaluate_readiness(session, envelope, route, context)
    if not readiness.ready:
        raise RejectionError(
            409,
            RejectionReason.NOT_READY,
            "not ready: " + "; ".join(f"{p.code.value} ({p.detail})" for p in readiness.problems),
        )

    now = context.now
    execution_id, plan_id = uuid4(), uuid4()
    uav_id = envelope.uav_ids[0]
    command = ExecutionCommand(
        schema_version=1,
        execution_id=execution_id,
        mission_id=mission.mission_id,
        uav_id=uav_id,
        authorization_revision=revision.revision,
        authorization_hash=revision.authorization_hash,
        interruption_policy=envelope.interruption_policy,
        plan=TaskPlan(
            schema_version=1,
            plan_id=plan_id,
            plan_version=1,
            mission_id=mission.mission_id,
            authorization_revision=revision.revision,
            authorization_hash=revision.authorization_hash,
            uav_id=uav_id,
            task_class=TaskClass.ZONE_SURVEY,
            waypoints=route.waypoints,
            cruise_speed_m_s=route.cruise_speed_m_s,
        ),
        issued_at=context.now,
        expires_at=context.now + timedelta(seconds=settings.command_ttl_s),
    )
    session.add(
        Execution(
            execution_id=execution_id,
            mission_id=mission.mission_id,
            run_id=run.run_id,
            approval_id=approval.approval_id,
            uav_id=uav_id,
            revision=revision.revision,
            authorization_hash=revision.authorization_hash,
            plan_id=plan_id,
            route_hash=plan.route_hash,
            command_json=command.model_dump_json(),
            state=ExecutionState.QUEUED,
            issued_at=command.issued_at,
            expires_at=command.expires_at,
            claim_count=0,
            updated_at=now,
        )
    )
    session.flush()
    assign_execution(session, uav_id, execution_id)
    mission.status = MissionStatus.DISPATCHED
    record_event(
        session,
        "ExecutionQueued",
        run_id=run.run_id,
        proposal_id=mission.proposal_id,
        mission_id=mission.mission_id,
        revision=revision.revision,
        approval_id=approval.approval_id,
        execution_id=execution_id,
        plan_id=plan_id,
        principal_id=operator.principal_id,
        payload={
            "uav_id": uav_id,
            "authorization_hash": revision.authorization_hash,
            "route_hash": plan.route_hash,
            "expires_at": command.expires_at.isoformat(),
        },
    )
    session.flush()
    return mission_view(session, mission, context)
