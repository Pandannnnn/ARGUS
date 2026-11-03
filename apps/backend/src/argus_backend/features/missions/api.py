"""Mission review HTTP routes (M1-MIS01). Approval and dispatch are M1-MIS02."""

from typing import Any

from argus_backend.features.missions import manual, proposals, queries, review
from argus_backend.features.missions.schemas import MissionSummary, MissionView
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
    "", queries.list_missions, methods=["GET"], response_model=list[MissionSummary]
)
router.add_api_route(
    "/{mission_id}",
    queries.read_mission,
    methods=["GET"],
    response_model=MissionView,
    responses=REFUSALS,
)
