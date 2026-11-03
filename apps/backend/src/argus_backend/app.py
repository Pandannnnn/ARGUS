"""Application composition. Business routes arrive through approved feature issues."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from argus_contracts import HealthResponse
from fastapi import FastAPI

from argus_backend.infrastructure.database import Database
from argus_backend.infrastructure.migrations import require_head
from argus_backend.infrastructure.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_environment()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(settings.database_url)
        try:
            require_head(database.engine)
            app.state.database = database
            yield
        finally:
            database.dispose()

    app = FastAPI(
        title="ARGUS",
        version="0.1.0",
        description="Local reconnaissance application foundation. Flight dispatch is not implemented.",
        lifespan=lifespan,
    )

    @app.get("/api/v1/health", response_model=HealthResponse, tags=["foundation"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok", mode="scaffold")

    return app
