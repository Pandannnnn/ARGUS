"""Agent proposals enter review as revision 1. A proposal never grants flight authority."""

from typing import Annotated

from argus_backend.features.missions.lifecycle import (
    build_envelope,
    catalog,
    create_mission,
    mission_view,
    view_context,
)
from argus_backend.features.missions.models import Mission, MissionOrigin
from argus_backend.features.missions.routes import compile_for
from argus_backend.features.missions.schemas import MissionSpec, MissionView
from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import MissionProposal, Principal, RejectionReason, Scope
from argus_contracts.common import sha256_digest
from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

Agent = Annotated[Principal, Depends(require_scope(Scope.MISSION_PROPOSE))]


def submit_proposal(
    proposal: MissionProposal,
    request: Request,
    response: Response,
    session: DbSession,
    agent: Agent,
) -> MissionView:
    """201 creates the mission. An exact repeat returns it (200); a changed one is 409."""

    # Serialize with concurrent submissions (e.g. an agent retry while the first is in
    # flight), so a repeat finds the committed mission instead of hitting the unique index.
    lock_for_write(session)
    mission, created = propose(session, proposal, catalog(request), agent)
    response.status_code = 201 if created else 200
    return mission_view(session, mission, view_context(request))


def propose(
    session: Session, proposal: MissionProposal, zones: ZoneCatalog, agent: Principal
) -> tuple[Mission, bool]:
    """Create the mission (True), or return it for an exact repeat (False); changed → 409.

    Shared by the HTTP route and the OpenClaw ``submit_proposal`` tool. Call with the write
    lock held. Never dispatches.
    """

    digest = sha256_digest(proposal)
    existing = session.scalars(
        select(Mission).where(Mission.proposal_id == proposal.proposal_id)
    ).one_or_none()
    if existing is not None:
        if existing.proposal_sha256 != digest:
            raise RejectionError(
                409,
                RejectionReason.DUPLICATE,
                f"proposal {proposal.proposal_id} was already submitted with different content",
            )
        return existing, False

    spec = MissionSpec(
        objective=proposal.objective,
        zone_id=proposal.zone_id,
        uav_ids=proposal.eligible_uav_ids,
        task_classes=proposal.requested_task_classes,
        limits=proposal.requested_limits,
        survey=proposal.survey,
    )  # interruption policy defaults to complete_approved_route (owner decision Q10)
    envelope = build_envelope(spec, zones)
    mission = create_mission(
        session,
        origin=MissionOrigin.AGENT,
        envelope=envelope,
        route=compile_for(envelope, zones),
        principal=agent,
        source_report_ids=proposal.source_report_ids,
        proposal_id=proposal.proposal_id,
        proposal_sha256=digest,
        rationale=proposal.rationale,
    )
    return mission, True
