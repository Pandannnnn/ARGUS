"""Application composition. Business routes arrive through approved feature issues."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from argus_contracts import CONTRACT_MODELS, HealthResponse
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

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

    _publish_contract_schemas(app)
    return app


def _publish_contract_schemas(app: FastAPI) -> None:
    """Expose shared transport contracts as OpenAPI components without adding routes.

    The dashboard generates its TypeScript types from these components. Endpoints that use
    the contracts are added by their own feature issues.
    """

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(
                title=app.title,
                version=app.version,
                description=app.description,
                routes=app.routes,
            )
            components = schema.setdefault("components", {}).setdefault("schemas", {})
            for model in CONTRACT_MODELS:
                model_schema = model.model_json_schema(
                    ref_template="#/components/schemas/{model}", mode="validation"
                )
                definitions = model_schema.pop("$defs", {})
                for name, definition in {**definitions, model.__name__: model_schema}.items():
                    if components.setdefault(name, definition) != definition:
                        raise RuntimeError(f"conflicting OpenAPI component schema: {name}")
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
