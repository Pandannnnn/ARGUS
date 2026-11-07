"""Mission HTTP routes: proposals, review (M1-MIS01), approval and dispatch (M1-MIS02), and
the executor-facing execution ledger."""

from typing import Any

from argus_backend.features.missions import (
    approve,
    dispatch,
    executions,
    manual,
    proposals,
    queries,
    review,
)
from argus_backend.features.missions.schemas import (
    ClaimResponse,
    ExecutionView,
    MissionSummary,
    MissionView,
    ZoneView,
)
from argus_contracts import RejectionResult
from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/missions", tags=["missions"])
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 404, 409, 422)
}

router.add_api_route(
    "/proposals",
    proposals.submit_proposal,
    methods=["POST"],
    status_code=201,
    response_model=MissionView,
    responses=REFUSALS | {200: {"model": MissionView, "description": "Exact repeat"}},
    summary="Submit an agent proposal for operator review",
)
router.add_api_route(
    "/manual",
    manual.create_manual_mission,
    methods=["POST"],
    status_code=201,
    response_model=MissionView,
    responses=REFUSALS,
    summary="Create an operator mission for review",
)
router.add_api_route(
    "/{mission_id}/review",
    review.review_mission,
    methods=["POST"],
    response_model=MissionView,
    responses=REFUSALS,
    summary="Modify, defer, reopen or reject a mission",
)
router.add_api_route(
    "/{mission_id}/approve",
    approve.approve_mission,
    methods=["POST"],
    response_model=MissionView,
    responses=REFUSALS,
    summary="Approve the reviewed revision and authorization hash (operator)",
)
router.add_api_route(
    "/{mission_id}/dispatch",
    dispatch.dispatch_mission,
    methods=["POST"],
    response_model=MissionView,
    responses=REFUSALS,
    summary="Recheck conditions and queue one execution of the approved revision (operator)",
)
router.add_api_route(
    "", queries.list_missions, methods=["GET"], response_model=list[MissionSummary]
)
zone_router = APIRouter(prefix="/api/v1/zones", tags=["missions"])
zone_router.add_api_route(
    "",
    queries.list_zones,
    methods=["GET"],
    response_model=list[ZoneView],
    responses=REFUSALS,
    summary="The zone catalog with caps and allowed UAVs",
)
router.add_api_route(
    "/{mission_id}",
    queries.read_mission,
    methods=["GET"],
    response_model=MissionView,
    responses=REFUSALS,
)

execution_router = APIRouter(prefix="/api/v1", tags=["executions"])
execution_router.add_api_route(
    "/executors/{uav_id}/commands/claim",
    executions.claim,
    methods=["POST"],
    response_model=ClaimResponse,
    responses=REFUSALS,
    summary="The UAV's open execution (same command on every claim), or no work",
)
execution_router.add_api_route(
    "/executions/{execution_id}/events",
    executions.report_event,
    methods=["POST"],
    response_model=ExecutionView,
    responses=REFUSALS,
    summary="Receipt, progress or terminal state from the assigned executor",
)
execution_router.add_api_route(
    "/executions/{execution_id}/abort",
    executions.abort,
    methods=["POST"],
    response_model=ExecutionView,
    responses=REFUSALS,
    summary="Operator abort: return home (default) or land here",
)
execution_router.add_api_route(
    "/executions/{execution_id}/resolve",
    executions.resolve,
    methods=["POST"],
    response_model=ExecutionView,
    responses=REFUSALS,
    summary="Close a queued or uncertain execution whose UAV is idle (operator)",
)
