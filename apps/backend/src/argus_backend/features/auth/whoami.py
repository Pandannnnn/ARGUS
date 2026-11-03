"""Report the principal behind the presented credential (never the credential itself)."""

from argus_backend.infrastructure.auth import CurrentPrincipal
from argus_contracts import Principal, RejectionResult
from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.get(
    "/whoami",
    response_model=Principal,
    responses={
        401: {"model": RejectionResult, "description": "Missing, unknown or revoked credential"}
    },
)
def whoami(principal: CurrentPrincipal) -> Principal:
    return principal
