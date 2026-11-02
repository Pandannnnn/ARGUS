"""Verify the public foundation contract without implying operational readiness."""

from argus_backend.app import create_app
from fastapi.testclient import TestClient


def test_health_explicitly_reports_scaffold_mode():
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/health").json() == {"status": "ok", "mode": "scaffold"}


def test_scaffold_exposes_no_flight_or_approval_operations():
    with TestClient(create_app()) as client:
        paths = client.get("/openapi.json").json()["paths"]
        assert set(paths) == {"/api/v1/health"}
