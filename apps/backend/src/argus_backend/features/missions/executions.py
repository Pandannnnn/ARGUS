"""The execution ledger: claim, executor events, expiry, uncertainty and reconciliation.

An execution's identity is persisted at dispatch, before any executor sees it. Every claim
returns that same command, so retries never create a new flight. Time-based changes (expiry,
a missing receipt, stale telemetry in flight) are derived whenever executions are read,
claimed or dispatched, and recorded as run events; there is no background timer. This gives
duplicate suppression and explicit uncertainty, not exactly-once physical execution.
"""

from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from argus_backend.features.fleet.registry import release_execution
from argus_backend.features.fleet.snapshot import UavSnapshot, uav_snapshot
from argus_backend.features.missions.models import (
    Execution,
    ExecutionEventRecord,
    Mission,
    MissionStatus,
)
from argus_backend.features.missions.schemas import (
    AbortOrder,
    AbortRequest,
    ClaimResponse,
    ExecutionView,
    ResolveRequest,
)
from argus_backend.features.runs.recording import record_event, require_active_run
from argus_backend.infrastructure.auth import require_executor_for, require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_backend.infrastructure.settings import Settings
from argus_contracts import (
    TERMINAL_STATES,
    ExecutionCommand,
    ExecutionEvent,
    ExecutionState,
    Principal,
    RejectionReason,
    Scope,
    can_transition,
)
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

OPEN_STATES = frozenset(
    {
        ExecutionState.QUEUED,
        ExecutionState.RECEIVED,
        ExecutionState.STARTED,
        ExecutionState.UNCERTAIN,
    }
)
EVENT_TYPES = {
    ExecutionState.RECEIVED: "ExecutionAccepted",
    ExecutionState.STARTED: "ExecutionStarted",
    ExecutionState.COMPLETED: "ExecutionCompleted",
    ExecutionState.FAILED: "ExecutionFailed",
    ExecutionState.ABORTED: "ExecutionAborted",
}

Claimer = Annotated[Principal, Depends(require_scope(Scope.EXECUTION_CLAIM))]
Reporter = Annotated[Principal, Depends(require_scope(Scope.EXECUTION_REPORT))]
Operator = Annotated[Principal, Depends(require_scope(Scope.MISSION_APPROVE))]
Aborter = Annotated[Principal, Depends(require_scope(Scope.EXECUTION_ABORT))]


# --- derived state -------------------------------------------------------------------------


def refresh(session: Session, execution: Execution, now: datetime, settings: Settings) -> None:
    """Apply expiry, missing-receipt and stale-telemetry rules as of ``now``."""

    state = execution.state
    if state not in OPEN_STATES:
        return
    uav = uav_snapshot(session, execution.uav_id, now, settings.telemetry_stale_s)
    fresh = uav is not None and uav.assessment.fresh
    if state is ExecutionState.QUEUED:
        if execution.first_claimed_at is None:
            if now >= execution.expires_at:
                finish(
                    session,
                    execution,
                    ExecutionState.FAILED,
                    "expired before claim",
                    now,
                    event_type="ExecutionExpired",
                )
        elif now >= execution.first_claimed_at + timedelta(seconds=settings.ack_timeout_s):
            _uncertain(
                session,
                execution,
                f"no receipt acknowledgement within {settings.ack_timeout_s:g} s of the claim",
                now,
            )
    elif state in (ExecutionState.RECEIVED, ExecutionState.STARTED):
        if not fresh:
            _uncertain(session, execution, f"{execution.uav_id} telemetry is stale", now)
    elif (
        fresh
        and uav is not None
        and uav.reported_execution_id == execution.execution_id
        and execution.state_before_uncertain in (ExecutionState.RECEIVED, ExecutionState.STARTED)
    ):
        restored = execution.state_before_uncertain
        _set(execution, restored, now)
        record_event(
            session,
            "ExecutionRestored",
            run_id=execution.run_id,
            mission_id=execution.mission_id,
            revision=execution.revision,
            execution_id=execution.execution_id,
            payload={"state": restored.value, "evidence": "fresh telemetry reports it"},
        )


def refresh_open(
    session: Session, now: datetime, settings: Settings, **where: Any
) -> list[Execution]:
    """Refresh every open execution matching ``where`` (e.g. ``mission_id=…``)."""

    query = select(Execution).where(Execution.state.in_(OPEN_STATES))
    for column, value in where.items():
        query = query.where(getattr(Execution, column) == value)
    executions = list(session.scalars(query.order_by(Execution.issued_at)))
    for execution in executions:
        refresh(session, execution, now, settings)
    return [e for e in executions if e.state in OPEN_STATES]


def open_run_executions(session: Session, run_id: UUID, request: Request) -> list[Execution]:
    """Executions of ``run_id`` still open after refreshing (blocks ending the run)."""

    return refresh_open(
        session, request.app.state.clock(), request.app.state.settings, run_id=run_id
    )


def finish(
    session: Session,
    execution: Execution,
    state: ExecutionState,
    detail: str | None,
    now: datetime,
    *,
    event_type: str,
    principal_id: UUID | None = None,
    sim_time_ns: int | None = None,
    payload: dict | None = None,
) -> None:
    """Terminal state: free the UAV slot and move the mission on (completed or approved)."""

    previous = execution.state
    _set(execution, state, now)
    execution.outcome_detail = detail
    release_execution(session, execution.uav_id, execution.execution_id)
    mission = session.get(Mission, execution.mission_id)
    if mission.status is MissionStatus.DISPATCHED:
        # Completed is final; after a failure or abort the operator may dispatch again.
        completed = state is ExecutionState.COMPLETED
        mission.status = MissionStatus.COMPLETED if completed else MissionStatus.APPROVED
    record_event(
        session,
        event_type,
        run_id=execution.run_id,
        mission_id=execution.mission_id,
        revision=execution.revision,
        approval_id=execution.approval_id,
        execution_id=execution.execution_id,
        plan_id=execution.plan_id,
        principal_id=principal_id,
        sim_time_ns=sim_time_ns,
        payload={"state": state.value, "from": previous.value, "detail": detail}
        | (payload or {})
        | {"mission_status": mission.status.value},
    )


def _uncertain(session: Session, execution: Execution, reason: str, now: datetime) -> None:
    execution.state_before_uncertain = execution.state
    execution.uncertain_reason = reason
    execution.state = ExecutionState.UNCERTAIN
    execution.updated_at = now
    record_event(
        session,
        "ExecutionUncertain",
        run_id=execution.run_id,
        mission_id=execution.mission_id,
        revision=execution.revision,
        execution_id=execution.execution_id,
        payload={"from": execution.state_before_uncertain.value, "reason": reason},
    )


def _set(execution: Execution, state: ExecutionState, now: datetime) -> None:
    execution.state = state
    execution.state_before_uncertain = None
    execution.uncertain_reason = None
    execution.updated_at = now


def _abort_order(execution: Execution) -> AbortOrder | None:
    if execution.abort_requested_at is None or execution.state not in OPEN_STATES:
        return None
    return AbortOrder(action=execution.abort_action, requested_at=execution.abort_requested_at)


def view(execution: Execution) -> ExecutionView:
    return ExecutionView(
        execution_id=execution.execution_id,
        mission_id=execution.mission_id,
        run_id=execution.run_id,
        approval_id=execution.approval_id,
        uav_id=execution.uav_id,
        revision=execution.revision,
        authorization_hash=execution.authorization_hash,
        plan_id=execution.plan_id,
        route_hash=execution.route_hash,
        state=execution.state,
        uncertain_reason=execution.uncertain_reason,
        outcome_detail=execution.outcome_detail,
        issued_at=execution.issued_at,
        expires_at=execution.expires_at,
        first_claimed_at=execution.first_claimed_at,
        last_claimed_at=execution.last_claimed_at,
        claim_count=execution.claim_count,
        updated_at=execution.updated_at,
        abort=_abort_order(execution),
    )


def _existing(session: Session, execution_id: UUID) -> Execution:
    execution = session.get(Execution, execution_id)
    if execution is None:
        raise RejectionError(
            404, RejectionReason.NOT_FOUND, f"execution {execution_id} does not exist"
        )
    return execution


# --- executor: claim ------------------------------------------------------------------------


def claim(uav_id: str, request: Request, session: DbSession, executor: Claimer) -> ClaimResponse:
    """The UAV's open execution, or no work. Repeated claims return the same command."""

    require_executor_for(executor, uav_id)
    lock_for_write(session)
    now, settings = request.app.state.clock(), request.app.state.settings
    for execution in refresh_open(session, now, settings, uav_id=uav_id):
        never_received = execution.state is ExecutionState.QUEUED or (
            execution.state is ExecutionState.UNCERTAIN
            and execution.state_before_uncertain is ExecutionState.QUEUED
        )
        if never_received and now >= execution.expires_at:
            continue  # an expired command is never handed out
        first = execution.first_claimed_at is None
        if first:
            execution.first_claimed_at = now
        execution.last_claimed_at = now
        execution.claim_count += 1
        if first:
            record_event(
                session,
                "ExecutionClaimed",
                run_id=execution.run_id,
                mission_id=execution.mission_id,
                revision=execution.revision,
                execution_id=execution.execution_id,
                plan_id=execution.plan_id,
                principal_id=executor.principal_id,
                payload={"uav_id": uav_id},
            )
        session.flush()
        return ClaimResponse(
            command=ExecutionCommand.model_validate_json(execution.command_json),
            state=execution.state,
            run_id=execution.run_id,
            claim_count=execution.claim_count,
            abort=_abort_order(execution),
        )
    return ClaimResponse(command=None, state=None, run_id=None, claim_count=0)


# --- executor: events -----------------------------------------------------------------------


def report_event(
    execution_id: UUID,
    event: ExecutionEvent,
    request: Request,
    session: DbSession,
    executor: Reporter,
) -> ExecutionView:
    """Receipt, progress or terminal state from the assigned executor; idempotent per event."""

    if event.execution_id != execution_id:
        raise RejectionError(
            422, RejectionReason.MALFORMED, "the event names a different execution"
        )
    lock_for_write(session)
    execution = _existing(session, execution_id)
    require_executor_for(executor, execution.uav_id)
    if event.uav_id != execution.uav_id:
        raise RejectionError(
            403, RejectionReason.WRONG_PRINCIPAL, "the event is from a different UAV"
        )
    if event.metadata.run_id != execution.run_id:
        raise RejectionError(
            422, RejectionReason.MALFORMED, f"the execution is recorded in run {execution.run_id}"
        )
    now = request.app.state.clock()
    event_id = event.metadata.event_id
    seen = session.get(ExecutionEventRecord, event_id)
    if seen is not None:
        if seen.execution_id != execution_id or seen.state is not event.state:
            raise RejectionError(
                409,
                RejectionReason.DUPLICATE,
                f"event {event_id} was already recorded with different content",
            )
        return view(execution)  # repeated delivery: already applied once

    current, target = execution.state, event.state
    if (
        current is ExecutionState.UNCERTAIN
        and execution.state_before_uncertain is ExecutionState.STARTED
        and target is ExecutionState.RECEIVED
    ):
        # A late receipt proves the executor has the command but must not undo progress.
        target = ExecutionState.STARTED
    if target is ExecutionState.ABORTED and execution.abort_requested_at is None:
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            "aborted is reported only after an operator abort; report failed instead",
        )
    if current is not target:
        if not can_transition(current, target):
            raise RejectionError(
                409,
                RejectionReason.INVALID_TRANSITION,
                f"execution is {current.value}; cannot report {target.value}",
            )
    session.add(
        ExecutionEventRecord(
            event_id=event_id,
            execution_id=execution_id,
            state=event.state,  # as reported, so a repeated delivery matches
            sim_time_ns=event.metadata.simulation_time_ns,
            received_at=now,
            event_json=event.model_dump_json(),
        )
    )
    if current is target:
        session.flush()
        return view(execution)  # the executor re-stating its current state
    common = {
        "sim_time_ns": event.metadata.simulation_time_ns,
        "payload": {"event_id": str(event_id)}
        | ({"reconciled_from": "uncertain"} if current is ExecutionState.UNCERTAIN else {}),
    }
    if target in TERMINAL_STATES:
        finish(
            session,
            execution,
            target,
            event.failure_reason,
            now,
            event_type=EVENT_TYPES[target],
            principal_id=executor.principal_id,
            **common,
        )
    else:
        _set(execution, target, now)
        record_event(
            session,
            EVENT_TYPES[target],
            run_id=execution.run_id,
            mission_id=execution.mission_id,
            revision=execution.revision,
            approval_id=execution.approval_id,
            execution_id=execution.execution_id,
            plan_id=execution.plan_id,
            principal_id=executor.principal_id,
            sim_time_ns=common["sim_time_ns"],
            payload=common["payload"] | {"state": target.value, "from": current.value},
        )
    session.flush()
    return view(execution)


# --- operator: abort ------------------------------------------------------------------------


def abort(
    execution_id: UUID,
    body: AbortRequest,
    request: Request,
    session: DbSession,
    operator: Aborter,
) -> ExecutionView:
    """Stop a flight. Unclaimed commands end at once; otherwise the executor is told on its
    next claim, flies the chosen action and reports ``aborted`` once landed and disarmed."""

    lock_for_write(session)
    now, settings = request.app.state.clock(), request.app.state.settings
    execution = _existing(session, execution_id)
    refresh(session, execution, now, settings)
    if execution.state not in OPEN_STATES:
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            f"execution is already {execution.state.value}",
        )
    if execution.state is ExecutionState.QUEUED and execution.first_claimed_at is None:
        finish(
            session,
            execution,
            ExecutionState.ABORTED,
            body.note or "aborted before any executor claimed it",
            now,
            event_type="ExecutionAborted",
            principal_id=operator.principal_id,
            payload={"action": body.action, "delivered": False},
        )
        session.flush()
        return view(execution)
    if execution.abort_action == body.action and execution.abort_requested_at is not None:
        return view(execution)  # a repeated request changes nothing
    if execution.abort_action == "land_here" and body.action == "return_home":
        # The executor is already landing in place and cannot take that back.
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            "land_here was already requested; a landing cannot become a return home",
        )
    execution.abort_action = body.action
    execution.abort_requested_at = execution.abort_requested_at or now
    execution.abort_principal_id = operator.principal_id
    execution.abort_note = body.note
    execution.updated_at = now
    record_event(
        session,
        "ExecutionAbortRequested",
        run_id=execution.run_id,
        mission_id=execution.mission_id,
        revision=execution.revision,
        execution_id=execution.execution_id,
        principal_id=operator.principal_id,
        payload={"action": body.action, "note": body.note, "state": execution.state.value},
    )
    session.flush()
    return view(execution)


# --- operator: reconciliation ---------------------------------------------------------------


def resolve(
    execution_id: UUID,
    body: ResolveRequest,
    request: Request,
    session: DbSession,
    operator: Operator,
) -> ExecutionView:
    """Close a queued or uncertain execution, only when the UAV is demonstrably idle."""

    lock_for_write(session)
    require_active_run(session)
    now, settings = request.app.state.clock(), request.app.state.settings
    execution = _existing(session, execution_id)
    refresh(session, execution, now, settings)
    if execution.state not in (ExecutionState.QUEUED, ExecutionState.UNCERTAIN):
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            f"only queued or uncertain executions can be resolved; this one is "
            f"{execution.state.value}",
        )
    uav = uav_snapshot(session, execution.uav_id, now, settings.telemetry_stale_s)
    problems = _not_idle(uav, execution.uav_id)
    if problems:
        raise RejectionError(
            409,
            RejectionReason.NOT_READY,
            f"cannot resolve while the UAV may be executing: {'; '.join(problems)}",
        )
    finish(
        session,
        execution,
        ExecutionState(body.state),
        body.note,
        now,
        event_type="ExecutionReconciled",
        principal_id=operator.principal_id,
        payload={
            "evidence": {
                "telemetry_received_at": uav.received_at.isoformat(),
                "telemetry_age_s": uav.assessment.age_s,
                "landed": uav.landed,
                "armed": uav.armed,
                "reported_execution_id": None,
            }
        },
    )
    session.flush()
    return view(execution)


def _not_idle(uav: UavSnapshot | None, uav_id: str) -> list[str]:
    if uav is None:
        return [f"{uav_id} is not registered"]
    problems = []
    if not uav.assessment.fresh:
        problems.append(f"{uav_id} telemetry is not fresh")
    if uav.landed is not True:
        problems.append(f"{uav_id} is not reported landed")
    if uav.armed is not False:
        problems.append(f"{uav_id} is not reported disarmed")
    if uav.reported_execution_id is not None:
        problems.append(f"{uav_id} reports execution {uav.reported_execution_id}")
    return problems
