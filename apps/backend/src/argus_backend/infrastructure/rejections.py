"""Refusals returned as the shared ``RejectionResult`` contract."""

from argus_contracts import RejectionReason, RejectionResult
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class RejectionError(Exception):
    """Raise from a use case or dependency to refuse a request without side effects."""

    def __init__(
        self,
        status_code: int,
        reason: RejectionReason,
        detail: str,
        *,
        expected_revision: int | None = None,
        actual_revision: int | None = None,
        authenticate: bool = False,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.authenticate = authenticate
        self.result = RejectionResult(
            schema_version=1,
            reason=reason,
            detail=detail,
            expected_revision=expected_revision,
            actual_revision=actual_revision,
        )


def install_rejection_handler(app: FastAPI) -> None:
    @app.exception_handler(RejectionError)
    async def _rejection(_: Request, error: RejectionError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if error.authenticate else None
        return JSONResponse(
            status_code=error.status_code,
            content=error.result.model_dump(mode="json", exclude_none=True),
            headers=headers,
        )
