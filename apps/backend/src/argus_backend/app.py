"""Application composition. Business routes arrive through approved feature issues."""

from argus_contracts import HealthResponse
from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(
        title="ARGUS",
        version="0.1.0",
        description="Local reconnaissance application foundation. Flight dispatch is not implemented.",
    )

    @app.get("/api/v1/health", response_model=HealthResponse, tags=["foundation"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok", mode="scaffold")

    return app
