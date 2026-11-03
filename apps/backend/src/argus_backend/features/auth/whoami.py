"""Report the principal behind the presented credential (never the credential itself)."""

from argus_backend.infrastructure.auth import CurrentPrincipal
from argus_contracts import Principal
from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.get("/whoami", response_model=Principal)
def whoami(principal: CurrentPrincipal) -> Principal:
    return principal
