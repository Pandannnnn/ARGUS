"""Read missions with their revision history, review decisions and report provenance."""

import json
from datetime import datetime
from typing import Annotated
from uuid import UUID

from argus_backend.features.missions.executions import refresh_open
from argus_backend.features.missions.lifecycle import existing_mission, mission_view, view_context
from argus_backend.features.missions.models import Mission, MissionRevisionRecord
from argus_backend.features.missions.schemas import MissionSummary, MissionView
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.settings import Settings
from argus_contracts import Principal, Scope
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

Reader = Annotated[Principal, Depends(require_scope(Scope.CONTEXT_READ))]


def list_missions(request: Request, session: DbSession, _: Reader) -> list[MissionSummary]:
    lock_for_write(session)  # deriving expiry/uncertainty below may write
    return mission_summaries(session, request.app.state.clock(), request.app.state.settings)


def mission_summaries(session: Session, now: datetime, settings: Settings) -> list[MissionSummary]:
    """Every mission's current status (also the agent's ``list_missions`` tool)."""

    refresh_open(session, now, settings)
    rows = session.execute(
        select(Mission, MissionRevisionRecord.envelope_json)
        .join(
            MissionRevisionRecord,
            (MissionRevisionRecord.mission_id == Mission.mission_id)
            & (MissionRevisionRecord.revision == Mission.current_revision),
        )
        .order_by(Mission.created_at)
    ).all()
    summaries = []
    for mission, envelope_json in rows:
        envelope = json.loads(envelope_json)
        summaries.append(
            MissionSummary(
                mission_id=mission.mission_id,
                origin=mission.origin,
                status=mission.status,
                current_revision=mission.current_revision,
                objective=envelope["objective"],
                zone_id=envelope["zone"]["zone_id"],
                created_at=mission.created_at,
            )
        )
    return summaries


def read_mission(mission_id: UUID, request: Request, session: DbSession, _: Reader) -> MissionView:
    lock_for_write(session)  # the view derives expiry/uncertainty, which may write
    return mission_view(session, existing_mission(session, mission_id), view_context(request))
