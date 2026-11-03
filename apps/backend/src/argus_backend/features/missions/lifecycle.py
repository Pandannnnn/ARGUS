"""Shared mission lifecycle steps: envelope building, creation and views."""

import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

from argus_backend.features.missions.models import (
    Mission,
    MissionOrigin,
    MissionRevisionRecord,
    MissionSourceReport,
    MissionStatus,
    ReviewDecision,
)
from argus_backend.features.missions.schemas import (
    DecisionView,
    MissionSpec,
    MissionView,
    RevisionView,
)
from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.features.runs.recording import record_event, require_active_run
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import (
    MissionEnvelope,
    Principal,
    RejectionReason,
    authorization_hash,
)
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session


def catalog(request: Request) -> ZoneCatalog:
    return request.app.state.zones


def build_envelope(spec: MissionSpec, zones: ZoneCatalog) -> MissionEnvelope:
    """Resolve the catalog zone and refuse anything outside its UAVs or caps."""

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
    )


def add_revision(
    session: Session, mission_id: UUID, revision: int, envelope: MissionEnvelope, by: UUID
) -> MissionRevisionRecord:
    record = MissionRevisionRecord(
        revision_id=uuid4(),
        mission_id=mission_id,
        revision=revision,
        envelope_json=envelope.model_dump_json(),
        authorization_hash=authorization_hash(envelope),
        created_by=by,
        created_at=datetime.now(UTC),
    )
    session.add(record)
    session.flush()
    return record


def create_mission(
    session: Session,
    *,
    origin: MissionOrigin,
    envelope: MissionEnvelope,
    principal: Principal,
    source_report_ids: tuple[UUID, ...],
    proposal_id: UUID | None = None,
    proposal_sha256: str | None = None,
    rationale: str | None = None,
    note: str | None = None,
) -> Mission:
    """Create a mission at revision 1, pending review, recorded in the active run."""

    run = require_active_run(session)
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
    revision = add_revision(session, mission.mission_id, 1, envelope, principal.principal_id)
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
            "zone_id": envelope.zone.zone_id,
            "source_report_ids": [str(r) for r in source_report_ids],
            "note": note,
        },
    )
    return mission


def mission_view(session: Session, mission: Mission) -> MissionView:
    revisions = session.scalars(
        select(MissionRevisionRecord)
        .where(MissionRevisionRecord.mission_id == mission.mission_id)
        .order_by(MissionRevisionRecord.revision)
    ).all()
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
        revisions=[
            RevisionView(
                revision_id=r.revision_id,
                revision=r.revision,
                envelope=MissionEnvelope.model_validate(json.loads(r.envelope_json)),
                authorization_hash=r.authorization_hash,
                created_by=r.created_by,
                created_at=r.created_at,
            )
            for r in revisions
        ],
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
    )


def existing_mission(session: Session, mission_id: UUID) -> Mission:
    mission = session.get(Mission, mission_id)
    if mission is None:
        raise RejectionError(404, RejectionReason.NOT_FOUND, f"mission {mission_id} does not exist")
    return mission
