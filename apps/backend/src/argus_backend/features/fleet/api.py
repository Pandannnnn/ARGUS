"""Fleet HTTP routes (M1-FLT01)."""

from typing import Any

from argus_backend.features.fleet import queries, runtime, telemetry
from argus_backend.features.fleet.schemas import (
    FleetView,
    RuntimeAck,
    RuntimeReportView,
    TelemetryAck,
    UavStatusView,
)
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
router.add_api_route(
    "/api/v1/executors/{uav_id}/runtime",
    runtime.ingest_runtime,
    methods=["POST"],
    response_model=RuntimeAck,
    responses=REFUSALS,
    summary="Report what this executor's UAV runtime loaded (launch verification)",
)
router.add_api_route(
    "/api/v1/fleet/{uav_id}/runtime",
    runtime.read_runtime,
    methods=["GET"],
    response_model=RuntimeReportView,
    responses=REFUSALS,
)
