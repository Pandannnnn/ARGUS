"""Verify the public foundation contract without implying operational readiness."""

import importlib.util
from pathlib import Path

from argus_backend.app import create_app
from argus_contracts import CONTRACT_MODELS
from fastapi.testclient import TestClient

CONTRACT_NAMES = [model.__name__ for model in CONTRACT_MODELS]


def test_health_explicitly_reports_scaffold_mode(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health").json() == {"status": "ok", "mode": "scaffold"}


# Health, credentials, runs, mission review/approval/dispatch, the execution ledger and fleet
# status. Operator abort arrives with the executor (M1-EXE01).
EXPECTED_PATHS = {
    "/api/v1/health": {"get"},
    "/api/v1/auth/whoami": {"get"},
    "/api/v1/runs": {"get", "post"},
    "/api/v1/runs/active": {"get"},
    "/api/v1/runs/{run_id}/end": {"post"},
    "/api/v1/runs/{run_id}/export": {"get"},
    "/api/v1/runs/{run_id}/configuration": {"get"},
    "/api/v1/run-profiles": {"get", "post"},
    "/api/v1/run-profiles/import": {"post"},
    "/api/v1/run-profiles/check": {"post"},
    "/api/v1/run-profiles/catalog": {"get"},
    "/api/v1/run-profiles/{profile_id}": {"get"},
    "/api/v1/run-profiles/{profile_id}/settings": {"put"},
    "/api/v1/run-profiles/{profile_id}/rename": {"post"},
    "/api/v1/run-profiles/{profile_id}/duplicate": {"post"},
    "/api/v1/run-profiles/{profile_id}/export": {"get"},
    "/api/v1/run-profiles/{profile_id}/launch-configuration": {"post"},
    "/api/v1/run-profiles/{profile_id}/launch-verification": {"post"},
    "/api/v1/runs/{run_id}/runtime": {"get"},
    "/api/v1/missions": {"get"},
    "/api/v1/missions/proposals": {"post"},
    "/api/v1/missions/manual": {"post"},
    "/api/v1/missions/{mission_id}": {"get"},
    "/api/v1/missions/{mission_id}/review": {"post"},
    "/api/v1/missions/{mission_id}/slam": {"get"},
    "/api/v1/missions/{mission_id}/approve": {"post"},
    "/api/v1/missions/{mission_id}/dispatch": {"post"},
    "/api/v1/executors/{uav_id}/commands/claim": {"post"},
    "/api/v1/executions/{execution_id}/events": {"post"},
    "/api/v1/executions/{execution_id}/abort": {"post"},
    "/api/v1/executions/{execution_id}/resolve": {"post"},
    "/api/v1/executors/{uav_id}/telemetry": {"post"},
    "/api/v1/fleet": {"get"},
    "/api/v1/fleet/{uav_id}": {"get"},
    "/api/v1/executors/{uav_id}/runtime": {"post"},
    "/api/v1/fleet/{uav_id}/runtime": {"get"},
    "/api/v1/auth/login": {"post"},
    "/api/v1/auth/logout": {"post"},
    "/api/v1/agent/analyze": {"post"},
    "/api/v1/agent/status": {"get"},
    "/api/v1/zones": {"get"},
    "/api/v1/agent/analyses": {"get"},
    "/api/v1/reports": {"get"},
    "/api/v1/reports/rejections": {"get"},
    "/api/v1/sightings": {"get"},
    "/api/v1/sightings/{observation_id}/picture": {"get"},
    "/api/v1/executors/{uav_id}/sync": {"post"},
    "/api/v1/sync": {"get"},
    "/api/v1/annotations": {"get"},
}


def test_exposes_exactly_the_implemented_operations(settings):
    with TestClient(create_app(settings)) as client:
        paths = client.get("/openapi.json").json()["paths"]
    assert {path: set(operations) for path, operations in paths.items()} == EXPECTED_PATHS


def test_shared_contracts_are_published_as_openapi_components_only(settings):
    with TestClient(create_app(settings)) as client:
        document = client.get("/openapi.json").json()
    components = document["components"]["schemas"]
    for name in CONTRACT_NAMES:
        assert name in components
    assert set(document["paths"]) == set(EXPECTED_PATHS)


def test_committed_dashboard_openapi_document_is_current():
    script = Path(__file__).resolve().parents[3] / "scripts" / "export_openapi.py"
    spec = importlib.util.spec_from_file_location("export_openapi", script)
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    assert exporter.TARGET.read_text(encoding="utf-8") == exporter.render(), (
        "Run: uv run --frozen python scripts/export_openapi.py && "
        "npm --prefix apps/dashboard run gen:api"
    )
