"""Fleet HTTP routes (M1-FLT01)."""

from typing import Any

from argus_backend.features.fleet import queries, telemetry
from argus_backend.features.fleet.schemas import FleetView, TelemetryAck, UavStatusView
from argus_contracts import RejectionResult
from fastapi import APIRouter

REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 404, 409)
}

router = APIRouter(tags=["fleet"])
router.add_api_route(
    "/api/v1/executors/{uav_id}/telemetry",
    telemetry.ingest_telemetry,
    methods=["POST"],
    response_model=TelemetryAck,
    responses=REFUSALS,
    summary="Report this executor's own UAV status",
)
router.add_api_route(
    "/api/v1/fleet",
    queries.read_fleet,
    methods=["GET"],
    response_model=FleetView,
    responses=REFUSALS,
)
router.add_api_route(
    "/api/v1/fleet/{uav_id}",
    queries.read_uav,
    methods=["GET"],
    response_model=UavStatusView,
    responses=REFUSALS,
)
