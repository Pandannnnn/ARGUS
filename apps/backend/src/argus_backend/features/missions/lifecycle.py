"""Shared mission lifecycle steps: envelope building, creation and views."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from argus_backend.features.fleet.snapshot import uav_snapshot
from argus_backend.features.missions import executions, readiness
from argus_backend.features.missions.models import (
    Approval,
    Execution,
    Mission,
    MissionOrigin,
    MissionRevisionRecord,
    MissionSourceReport,
    MissionStatus,
    ReviewDecision,
    RoutePlan,
)
from argus_backend.features.missions.participants import require_participants
from argus_backend.features.missions.patterns import resolve_survey
from argus_backend.features.missions.schemas import (
    ApprovalView,
    DecisionView,
    MissionSpec,
    MissionView,
    ReadinessProblemView,
    ReadinessView,
    RevisionView,
)
from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.features.reports.queries import missing_reports
from argus_backend.features.runs.recording import record_event, require_active_run
from argus_backend.infrastructure.rejections import RejectionError
from argus_backend.infrastructure.settings import Settings
from argus_contracts import (
    CompiledRoute,
    MissionEnvelope,
    Principal,
    RejectionReason,
    authorization_hash,
    route_hash,
)
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session


def catalog(request: Request) -> ZoneCatalog:
    return request.app.state.zones


@dataclass(frozen=True)
class ViewContext:
    """What a mission view needs to evaluate readiness at one instant."""

    zones: ZoneCatalog
    now: datetime
    stale_after_s: float
    min_battery_pct: float
    settings: Settings


def view_context(request: Request) -> ViewContext:
    settings = request.app.state.settings
    return ViewContext(
        zones=catalog(request),
        now=request.app.state.clock(),
        stale_after_s=settings.telemetry_stale_s,
        min_battery_pct=settings.min_battery_pct,
        settings=settings,
    )


def build_envelope(spec: MissionSpec, zones: ZoneCatalog) -> MissionEnvelope:
    """Resolve the catalog zone and survey pattern; refuse anything outside the catalog."""

    entry = zones.zones.get(spec.zone_id)
    if entry is None:
        raise RejectionError(422, RejectionReason.OUT_OF_ENVELOPE, f"unknown zone {spec.zone_id}")
    foreign = set(spec.uav_ids) - set(entry.uav_ids)
    if foreign:
        raise RejectionError(
            422,
            RejectionReason.OUT_OF_ENVELOPE,
            f"{', '.join(sorted(foreign))} may not fly {spec.zone_id}",
        )
    problems = entry.caps.violations(spec.limits)
    if problems:
        raise RejectionError(
            422,
            RejectionReason.OUT_OF_ENVELOPE,
            f"limits exceed {spec.zone_id} caps: {'; '.join(problems)}",
        )
    return MissionEnvelope(
        objective=spec.objective,
        zone=entry.zone,
        uav_ids=spec.uav_ids,
        task_classes=spec.task_classes,
        limits=spec.limits,
        interruption_policy=spec.interruption_policy,
        survey=resolve_survey(spec.survey, entry),
    )


def add_revision(
    session: Session,
    mission_id: UUID,
    revision: int,
    envelope: MissionEnvelope,
    route: CompiledRoute,
    by: UUID,
) -> MissionRevisionRecord:
    """Store an immutable revision together with the route compiled for it."""

    now = datetime.now(UTC)
    record = MissionRevisionRecord(
        revision_id=uuid4(),
        mission_id=mission_id,
        revision=revision,
        envelope_json=envelope.model_dump_json(),
        authorization_hash=authorization_hash(envelope),
        created_by=by,
        created_at=now,
    )
    session.add(record)
    session.flush()
    session.add(
        RoutePlan(
            revision_id=record.revision_id,
            route_json=route.model_dump_json(),
            route_hash=route_hash(route),
            generator_version=route.generator_version,
            created_at=now,
        )
    )
    session.flush()
    return record


def create_mission(
    session: Session,
    *,
    origin: MissionOrigin,
    envelope: MissionEnvelope,
    route: CompiledRoute,
    principal: Principal,
    source_report_ids: tuple[UUID, ...],
    proposal_id: UUID | None = None,
    proposal_sha256: str | None = None,
    rationale: str | None = None,
    note: str | None = None,
) -> Mission:
    """Create a mission at revision 1, pending review, recorded in the active run."""

    run = require_active_run(session)
    # A configured run's missions may only name its participants (ADR 0023).
    require_participants(session, run, envelope.uav_ids)
    # Provenance: a mission may only cite reports this run actually accepted.
    unknown = missing_reports(session, run.run_id, source_report_ids)
    if unknown:
        raise RejectionError(
            409,
            RejectionReason.UNKNOWN_REPORT,
            "not accepted reports of the active run: " + ", ".join(map(str, unknown)),
        )
    mission = Mission(
        mission_id=uuid4(),
        run_id=run.run_id,
        origin=origin,
        proposal_id=proposal_id,
        proposal_sha256=proposal_sha256,
        rationale=rationale,
        status=MissionStatus.PENDING_REVIEW,
        current_revision=1,
        created_by=principal.principal_id,
        created_at=datetime.now(UTC),
    )
    session.add(mission)
    session.flush()
    revision = add_revision(session, mission.mission_id, 1, envelope, route, principal.principal_id)
    for report_id in dict.fromkeys(source_report_ids):
        session.add(MissionSourceReport(mission_id=mission.mission_id, report_id=report_id))
    record_event(
        session,
        "MissionProposed",
        run_id=run.run_id,
        proposal_id=proposal_id,
        mission_id=mission.mission_id,
        revision=1,
        principal_id=principal.principal_id,
        payload={
            "origin": origin.value,
            "authorization_hash": revision.authorization_hash,
            "route_hash": route_hash(route),
            "zone_id": envelope.zone.zone_id,
            "source_report_ids": [str(r) for r in source_report_ids],
            "note": note,
        },
    )
    return mission


def mission_view(session: Session, mission: Mission, context: ViewContext) -> MissionView:
    # Derive expiry/uncertainty first: it can move the mission on (e.g. back to approved).
    executions.refresh_open(session, context.now, context.settings, mission_id=mission.mission_id)
    rows = session.execute(
        select(MissionRevisionRecord, RoutePlan)
        .outerjoin(RoutePlan, RoutePlan.revision_id == MissionRevisionRecord.revision_id)
        .where(MissionRevisionRecord.mission_id == mission.mission_id)
        .order_by(MissionRevisionRecord.revision)
    ).all()
    revisions = [
        RevisionView(
            revision_id=r.revision_id,
            revision=r.revision,
            envelope=MissionEnvelope.model_validate(json.loads(r.envelope_json)),
            authorization_hash=r.authorization_hash,
            route=CompiledRoute.model_validate_json(plan.route_json) if plan else None,
            route_hash=plan.route_hash if plan else None,
            created_by=r.created_by,
            created_at=r.created_at,
        )
        for r, plan in rows
    ]
    decisions = session.scalars(
        select(ReviewDecision)
        .where(ReviewDecision.mission_id == mission.mission_id)
        .order_by(ReviewDecision.decided_at)
    ).all()
    reports = session.scalars(
        select(MissionSourceReport.report_id).where(
            MissionSourceReport.mission_id == mission.mission_id
        )
    ).all()
    return MissionView(
        mission_id=mission.mission_id,
        run_id=mission.run_id,
        origin=mission.origin,
        status=mission.status,
        current_revision=mission.current_revision,
        proposal_id=mission.proposal_id,
        rationale=mission.rationale,
        source_report_ids=sorted(reports, key=str),
        created_by=mission.created_by,
        created_at=mission.created_at,
        revisions=revisions,
        decisions=[
            DecisionView(
                action=d.action,
                expected_revision=d.expected_revision,
                resulting_revision=d.resulting_revision,
                resulting_status=d.resulting_status,
                principal_id=d.principal_id,
                note=d.note,
                decided_at=d.decided_at,
            )
            for d in decisions
        ],
        readiness=_readiness(session, revisions[-1], context),
        approval=_approval_view(current_approval(session, mission)),
        executions=[
            executions.view(e)
            for e in session.scalars(
                select(Execution)
                .where(Execution.mission_id == mission.mission_id)
                .order_by(Execution.issued_at.desc())
            )
        ],
    )


def current_revision_record(session: Session, mission: Mission) -> MissionRevisionRecord:
    return session.scalars(
        select(MissionRevisionRecord).where(
            MissionRevisionRecord.mission_id == mission.mission_id,
            MissionRevisionRecord.revision == mission.current_revision,
        )
    ).one()


def current_approval(session: Session, mission: Mission) -> Approval | None:
    """The standing approval of the current revision (withdrawn on modify or defer)."""

    return session.scalars(
        select(Approval)
        .where(
            Approval.mission_id == mission.mission_id,
            Approval.revision == mission.current_revision,
            Approval.withdrawn_at.is_(None),
        )
        .order_by(Approval.approved_at.desc())
    ).first()


def _approval_view(approval: Approval | None) -> ApprovalView | None:
    if approval is None:
        return None
    return ApprovalView(
        approval_id=approval.approval_id,
        revision=approval.revision,
        authorization_hash=approval.authorization_hash,
        operator_principal_id=approval.operator_principal_id,
        approved_at=approval.approved_at,
    )


def evaluate_readiness(
    session: Session,
    envelope: MissionEnvelope,
    route: CompiledRoute | None,
    context: ViewContext,
) -> readiness.Readiness:
    """Readiness now. The UAV's open executions (of any mission) are refreshed first, so an
    expired or finished one no longer holds the UAV slot."""

    executions.refresh_open(session, context.now, context.settings, uav_id=envelope.uav_ids[0])
    return readiness.evaluate(
        route,
        envelope,
        context.zones.zones.get(envelope.zone.zone_id),
        uav_snapshot(session, envelope.uav_ids[0], context.now, context.stale_after_s),
        min_battery_pct=context.min_battery_pct,
    )


def _readiness(session: Session, current: RevisionView, context: ViewContext) -> ReadinessView:
    result = evaluate_readiness(session, current.envelope, current.route, context)
    return ReadinessView(
        ready=result.ready,
        uav_id=result.uav_id,
        evaluated_at=context.now,
        stale_after_s=context.stale_after_s,
        min_battery_pct=context.min_battery_pct,
        problems=[ReadinessProblemView(code=p.code, detail=p.detail) for p in result.problems],
    )


def existing_mission(session: Session, mission_id: UUID) -> Mission:
    mission = session.get(Mission, mission_id)
    if mission is None:
        raise RejectionError(404, RejectionReason.NOT_FOUND, f"mission {mission_id} does not exist")
    return mission
