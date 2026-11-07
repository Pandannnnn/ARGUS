"""Read missions with their revision history, review decisions and report provenance."""

import json
from datetime import datetime
from typing import Annotated
from uuid import UUID

from argus_backend.features.missions.executions import refresh_open
from argus_backend.features.missions.lifecycle import existing_mission, mission_view, view_context
from argus_backend.features.missions.models import Mission, MissionRevisionRecord
from argus_backend.features.missions.schemas import MissionSummary, MissionView, ZoneView
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.settings import Settings
from argus_contracts import Principal, Scope
from fastapi import Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

Reader = Annotated[Principal, Depends(require_scope(Scope.CONTEXT_READ))]


RunFilter = Annotated[UUID | None, Query(description="Only missions of this run")]


def list_missions(
    request: Request, session: DbSession, _: Reader, run_id: RunFilter = None
) -> list[MissionSummary]:
    lock_for_write(session)  # deriving expiry/uncertainty below may write
    return mission_summaries(
        session, request.app.state.clock(), request.app.state.settings, run_id=run_id
    )


def mission_summaries(
    session: Session, now: datetime, settings: Settings, *, run_id: UUID | None = None
) -> list[MissionSummary]:
    """Every mission's current status (also the agent's ``list_missions`` tool)."""

    refresh_open(session, now, settings)
    query = (
        select(Mission, MissionRevisionRecord.envelope_json)
        .join(
            MissionRevisionRecord,
            (MissionRevisionRecord.mission_id == Mission.mission_id)
            & (MissionRevisionRecord.revision == Mission.current_revision),
        )
        .order_by(Mission.created_at)
    )
    if run_id is not None:
        query = query.where(Mission.run_id == run_id)
    rows = session.execute(query).all()
    summaries = []
    for mission, envelope_json in rows:
        envelope = json.loads(envelope_json)
        summaries.append(
            MissionSummary(
                mission_id=mission.mission_id,
                run_id=mission.run_id,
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


def list_zones(request: Request, _: Reader) -> list[ZoneView]:
    """The zone catalog: what a proposal or manual mission may name, and its caps."""

    return [
        ZoneView(
            zone_id=zone_id,
            frame_id=entry.zone.frame_id,
            polygon_m=[tuple(vertex) for vertex in entry.zone.polygon_m],
            uav_ids=list(entry.uav_ids),
            caps=entry.caps.model_dump(),
            route_altitude_m=entry.route.altitude_m,
            route_cruise_speed_m_s=entry.route.cruise_speed_m_s,
            scenario_verified=entry.scenario_verification is not None,
            note=entry.note,
        )
        for zone_id, entry in sorted(request.app.state.zones.zones.items())
    ]
