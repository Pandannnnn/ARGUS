"""Application composition. Business routes arrive through approved feature issues."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from argus_contracts import CONTRACT_MODELS, HealthResponse
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from argus_backend.features.auth import whoami
from argus_backend.features.fleet import api as fleet_api
from argus_backend.features.missions import api as missions_api
from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.features.reports import api as reports_api
from argus_backend.features.reports.monitor import Monitor
from argus_backend.features.reports.poller import run_poller
from argus_backend.features.runs import api as runs_api
from argus_backend.infrastructure.auth import Authenticator, PrincipalStore
from argus_backend.infrastructure.database import Database
from argus_backend.infrastructure.migrations import require_head
from argus_backend.infrastructure.rejections import install_rejection_handler
from argus_backend.infrastructure.settings import Settings

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_environment()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(settings.database_url)
        poller: asyncio.Task[None] | None = None
        try:
            require_head(database.engine)
            app.state.database = database
            app.state.settings = settings
            app.state.clock = lambda: datetime.now(UTC)  # replaceable in tests
            app.state.zones = ZoneCatalog.load(settings.zones_dir)  # invalid catalog stops startup
            authenticator = Authenticator(PrincipalStore(settings.principals_file))
            authenticator.refresh()  # an unreadable, tampered or unsafe store stops startup
            app.state.authenticator = authenticator
            app.state.report_monitor = None
            if settings.report_monitor is not None:
                # An invalid monitor file stops startup, like the zone catalog.
                app.state.report_monitor = Monitor.load(settings.report_monitor, app.state.zones)
                poller = asyncio.create_task(run_poller(app, app.state.report_monitor))
            else:
                logger.info("ARGUS_REPORT_MONITOR is unset: report polling is off")
            yield
        finally:
            if poller is not None:
                poller.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await poller
            database.dispose()

    app = FastAPI(
        title="ARGUS",
        version="0.1.0",
        description="Local supervised reconnaissance backend (M1).",
        lifespan=lifespan,
    )

    @app.get("/api/v1/health", response_model=HealthResponse, tags=["foundation"])
    def health() -> HealthResponse:
        return HealthResponse(status="ok", mode="scaffold")

    install_rejection_handler(app)
    app.include_router(whoami.router)
    app.include_router(runs_api.router)
    app.include_router(missions_api.router)
    app.include_router(missions_api.execution_router)
    app.include_router(fleet_api.router)
    app.include_router(reports_api.router)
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
                    existing = components.setdefault(name, definition)
                    # A route may already have emitted this contract; FastAPI omits
                    # ``"default": null``. Any other difference is a real conflict.
                    if _without_null_defaults(existing) != _without_null_defaults(definition):
                        raise RuntimeError(f"conflicting OpenAPI component schema: {name}")
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]


def _without_null_defaults(schema: Any) -> Any:
    if isinstance(schema, dict):
        return {
            key: _without_null_defaults(value)
            for key, value in schema.items()
            if not (key == "default" and value is None)
        }
    if isinstance(schema, list):
        return [_without_null_defaults(item) for item in schema]
    return schema
