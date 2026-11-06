"""Report HTTP routes: read-only. The poller is the only way reports enter (no POST)."""

from typing import Any

from argus_backend.features.reports import queries
from argus_backend.features.reports.schemas import ReportRejectionView, ReportView
from argus_contracts import RejectionResult
from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403)
}

router.add_api_route(
    "",
    queries.list_reports,
    methods=["GET"],
    response_model=list[ReportView],
    responses=REFUSALS,
    summary="List a run's accepted reports",
)
router.add_api_route(
    "/rejections",
    queries.list_rejections,
    methods=["GET"],
    response_model=list[ReportRejectionView],
    responses=REFUSALS,
    summary="List a run's rejected feed items and why",
)
