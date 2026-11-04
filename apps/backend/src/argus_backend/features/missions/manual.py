"""Operator-created missions enter the same review lifecycle as agent proposals."""

from typing import Annotated

from argus_backend.features.missions.lifecycle import (
    build_envelope,
    catalog,
    create_mission,
    mission_view,
    view_context,
)
from argus_backend.features.missions.models import MissionOrigin
from argus_backend.features.missions.routes import compile_for
from argus_backend.features.missions.schemas import ManualMissionRequest, MissionView
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession
from argus_contracts import Principal, Scope
from fastapi import Depends, Request

Operator = Annotated[Principal, Depends(require_scope(Scope.MISSION_MANUAL))]


def create_manual_mission(
    body: ManualMissionRequest, request: Request, session: DbSession, operator: Operator
) -> MissionView:
    envelope = build_envelope(body, catalog(request))
    mission = create_mission(
        session,
        origin=MissionOrigin.MANUAL,
        envelope=envelope,
        route=compile_for(envelope, catalog(request)),
        principal=operator,
        source_report_ids=body.source_report_ids,
        note=body.note,
    )
    return mission_view(session, mission, view_context(request))
