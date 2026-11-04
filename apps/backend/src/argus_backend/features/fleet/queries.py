"""The fleet board: every registered UAV with explicit freshness, availability and reasons."""

from typing import Annotated

from argus_backend.features.fleet.models import UavTelemetry
from argus_backend.features.fleet.registry import active_uav, list_uavs
from argus_backend.features.fleet.schemas import FleetView, UavStatusView
from argus_backend.features.fleet.views import uav_status
from argus_backend.features.runs.recording import active_run
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession
from argus_contracts import Principal, Scope
from fastapi import Depends, Request

Reader = Annotated[Principal, Depends(require_scope(Scope.CONTEXT_READ))]


def read_fleet(request: Request, session: DbSession, _: Reader) -> FleetView:
    now = request.app.state.clock()
    stale_after_s = request.app.state.settings.telemetry_stale_s
    run = active_run(session)
    return FleetView(
        run_id=run.run_id if run else None,
        generated_at=now,
        stale_after_s=stale_after_s,
        uavs=[
            uav_status(uav, session.get(UavTelemetry, uav.uav_id), now, stale_after_s)
            for uav in list_uavs(session)
        ],
    )


def read_uav(uav_id: str, request: Request, session: DbSession, _: Reader) -> UavStatusView:
    uav = active_uav(session, uav_id)
    return uav_status(
        uav,
        session.get(UavTelemetry, uav_id),
        request.app.state.clock(),
        request.app.state.settings.telemetry_stale_s,
    )
