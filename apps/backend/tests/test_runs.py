"""Run manifests, consequential events, model exchanges, artifacts and export (M1-RUN01)."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from argus_backend.app import create_app
from argus_backend.features.runs.models import ClockKind
from argus_backend.features.runs.recording import (
    active_run,
    record_event,
    record_model_exchange,
    register_artifact,
)
from argus_backend.features.runs.repository import add_run
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.database import Database
from argus_backend.infrastructure.migrations import alembic_config, head_revision
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

NOW = datetime(2026, 11, 4, 8, 0, tzinfo=UTC)
PROVIDER_KEY = "sk-live-0123456789abcdefghij"


@pytest.fixture
def tokens(principals_file):
    store = PrincipalStore(principals_file)
    return {
        kind.value: store.add(kind, uav_id="uav-1" if kind is PrincipalKind.EXECUTOR else None)[1]
        for kind in PrincipalKind
    }


@pytest.fixture
def client(settings, tokens):
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def start(client, tokens, **body):
    response = client.post("/api/v1/runs", json=body, headers=auth(tokens["operator"]))
    assert response.status_code == 201, response.text
    return response.json()


def export(client, tokens, run_id):
    response = client.get(f"/api/v1/runs/{run_id}/export", headers=auth(tokens["operator"]))
    assert response.status_code == 200, response.text
    return response


def test_operator_starts_one_active_run_with_a_manifest(client, tokens):
    run = start(client, tokens, label="smoke")
    assert run["status"] == "active" and run["clock_kind"] == "simulation"

    again = client.post("/api/v1/runs", json={}, headers=auth(tokens["operator"]))
    assert again.status_code == 409 and again.json()["reason"] == "invalid_transition"

    active = client.get("/api/v1/runs/active", headers=auth(tokens["agent"])).json()
    assert active["run_id"] == run["run_id"]

    manifest = export(client, tokens, run["run_id"]).json()["manifest"]
    assert manifest["schema_revision"] == head_revision()
    assert manifest["packages"]["argus-backend"] and manifest["packages"]["argus-contracts"]
    assert set(manifest["git"]) == {"commit", "dirty"}
    assert manifest["simulation_pins"]["px4"]["tag"] == "v1.17.0"


def test_only_the_operator_manages_runs(client, tokens):
    for kind in ("agent", "executor"):
        response = client.post("/api/v1/runs", json={}, headers=auth(tokens[kind]))
        assert response.status_code == 403 and response.json()["reason"] == "missing_scope"
    assert client.post("/api/v1/runs", json={}).status_code == 401


def test_ending_a_run_allows_the_next_one(client, tokens):
    first = start(client, tokens)
    ended = client.post(f"/api/v1/runs/{first['run_id']}/end", headers=auth(tokens["operator"]))
    assert ended.json()["status"] == "ended"
    twice = client.post(f"/api/v1/runs/{first['run_id']}/end", headers=auth(tokens["operator"]))
    assert twice.status_code == 409
    none = client.get("/api/v1/runs/active", headers=auth(tokens["operator"]))
    assert none.status_code == 404 and none.json()["reason"] == "no_active_run"
    second = start(client, tokens)
    assert second["run_id"] != first["run_id"]
    events = export(client, tokens, first["run_id"]).json()["events"]
    assert [e["event_type"] for e in events] == ["RunStarted", "RunEnded"]


def test_run_is_committed_before_the_start_response_is_sent(settings, tokens, migrated_url):
    """A client that starts a run and immediately records into it must find the run."""

    database_file = migrated_url.removeprefix("sqlite:///")
    rows_when_response_started = []
    app = create_app(settings)

    class ObserveResponseStart:
        def __init__(self, inner):
            self.inner = inner

        async def __call__(self, scope, receive, send):
            async def observe(message):
                if message["type"] == "http.response.start" and scope["path"] == "/api/v1/runs":
                    with sqlite3.connect(database_file) as connection:
                        count = connection.execute("SELECT count(*) FROM runs").fetchone()[0]
                    rows_when_response_started.append(count)
                await send(message)

            await self.inner(scope, receive, observe if scope["type"] == "http" else send)

    app.add_middleware(ObserveResponseStart)
    with TestClient(app) as test_client:
        start(test_client, tokens)
    assert rows_when_response_started == [1]


def test_migration_ends_runs_recorded_before_run_lifecycles(database_url):
    command.upgrade(alembic_config(database_url), "0001_runs")
    with sqlite3.connect(database_url.removeprefix("sqlite:///")) as connection:
        for _ in range(2):
            connection.execute(
                "INSERT INTO runs VALUES (?, 'simulation', 'legacy', '2026-11-03 08:00:00')",
                (uuid4().hex,),
            )
    command.upgrade(alembic_config(database_url), "head")
    database = Database(database_url)
    try:
        with database.unit_of_work() as session:
            assert active_run(session) is None
            add_run(session, run_id=uuid4(), clock_kind=ClockKind.SIMULATION, created_at=NOW)
            assert active_run(session) is not None
    finally:
        database.dispose()


def test_unknown_run_is_not_found(client, tokens):
    response = client.get(f"/api/v1/runs/{uuid4()}/export", headers=auth(tokens["operator"]))
    assert response.status_code == 404 and response.json()["reason"] == "not_found"


def test_database_allows_at_most_one_active_run(migrated_url):
    database = Database(migrated_url)
    try:
        with database.unit_of_work() as session:
            add_run(session, run_id=uuid4(), clock_kind=ClockKind.WALL, created_at=NOW)
        with pytest.raises(IntegrityError), database.unit_of_work() as session:
            add_run(session, run_id=uuid4(), clock_kind=ClockKind.WALL, created_at=NOW)
    finally:
        database.dispose()


def test_recording_requires_an_active_run(migrated_url):
    database = Database(migrated_url)
    try:
        with pytest.raises(RejectionError) as refused, database.unit_of_work() as session:
            record_event(session, "MissionProposed", proposal_id=uuid4())
        assert refused.value.result.reason == "no_active_run"
    finally:
        database.dispose()


def test_export_correlates_proposal_approval_and_execution(client, tokens):
    run = start(client, tokens)
    proposal, mission, approval, execution, plan = (uuid4() for _ in range(5))
    database = client.app.state.database
    with database.unit_of_work() as session:
        record_event(session, "ReportIngested", payload={"report": "synthetic-1"})
        record_event(
            session, "MissionProposed", proposal_id=proposal, mission_id=mission, revision=1
        )
        record_event(session, "MissionRevised", mission_id=mission, revision=2)
        record_event(
            session, "MissionApproved", mission_id=mission, revision=2, approval_id=approval
        )
        record_event(
            session, "ExecutionQueued", mission_id=mission, execution_id=execution, plan_id=plan
        )
        record_event(
            session,
            "ExecutionStarted",
            execution_id=execution,
            mission_id=mission,
            sim_time_ns=12_000_000_000,
        )

    body = export(client, tokens, run["run_id"]).json()
    assert [e["sequence"] for e in body["events"]] == list(range(1, 8))
    correlation = body["missions"][str(mission)]
    assert correlation["proposal_ids"] == [str(proposal)]
    assert correlation["approval_ids"] == [str(approval)]
    assert correlation["execution_ids"] == [str(execution)]
    assert correlation["plan_ids"] == [str(plan)]
    assert correlation["revisions"] == [1, 2]
    assert correlation["event_sequences"] == [3, 4, 5, 6, 7]


def test_simulation_wall_and_duration_times_stay_distinct(client, tokens):
    run = start(client, tokens)
    with client.app.state.database.unit_of_work() as session:
        record_event(session, "ExecutionStarted", sim_time_ns=5_000_000_000, duration_wall_ms=12.5)
        with pytest.raises(ValueError):
            record_event(session, "ExecutionStarted", sim_time_ns=-1)
    event = export(client, tokens, run["run_id"]).json()["events"][-1]
    assert event["sim_time_ns"] == 5_000_000_000
    assert event["duration_wall_ms"] == 12.5
    assert datetime.fromisoformat(event["recorded_at"]).tzinfo is not None


def test_model_exchanges_keep_responses_and_errors_without_credentials(client, tokens):
    run = start(client, tokens)
    request = {
        "url": "https://provider.invalid/v1/responses",
        "headers": {"Authorization": f"Bearer {PROVIDER_KEY}", "X-Api-Key": PROVIDER_KEY},
        "body": {"model": "gpt-test", "input": f"use key {PROVIDER_KEY} and {tokens['agent']}"},
    }
    with client.app.state.database.unit_of_work() as session:
        record_model_exchange(
            session,
            provider="openclaw",
            model="gpt-test",
            request=request,
            response={"output": "propose zone demo-zone-a", "usage": {"tokens": 42}},
            started_at=NOW,
            duration_wall_ms=840.0,
        )
        record_model_exchange(
            session,
            provider="openclaw",
            model="gpt-test",
            request=request,
            error=f"401 from provider: invalid key {PROVIDER_KEY}",
            started_at=NOW,
            duration_wall_ms=120.0,
        )
        record_event(session, "ExecutionFailed", payload={"reason": "provider rejected the key"})

    response = export(client, tokens, run["run_id"])
    exchanges = response.json()["model_exchanges"]
    # Usage counts are data, not credentials, and survive redaction.
    assert exchanges[0]["response"] == {
        "output": "propose zone demo-zone-a",
        "usage": {"tokens": 42},
    }
    assert exchanges[0]["request"]["headers"] == {
        "Authorization": "[REDACTED]",
        "X-Api-Key": "[REDACTED]",
    }
    assert exchanges[1]["response"] is None
    assert exchanges[1]["error"] == "401 from provider: invalid key [REDACTED]"
    assert response.json()["events"][-1]["event_type"] == "ExecutionFailed"
    for secret in (PROVIDER_KEY, *tokens.values()):
        assert secret not in response.text


def test_records_survive_restart(settings, tokens):
    with TestClient(create_app(settings)) as client:
        run = start(client, tokens, label="before restart")
        with client.app.state.database.unit_of_work() as session:
            record_event(session, "MissionProposed", proposal_id=uuid4(), sim_time_ns=7)
    with TestClient(create_app(settings)) as client:
        body = export(client, tokens, run["run_id"]).json()
    assert body["run"]["label"] == "before restart" and body["run"]["status"] == "active"
    assert body["manifest"]["schema_revision"] == head_revision()
    assert [e["event_type"] for e in body["events"]] == ["RunStarted", "MissionProposed"]
    assert body["events"][1]["sim_time_ns"] == 7


def test_artifacts_are_file_backed_and_checksummed(client, tokens, settings, tmp_path):
    run = start(client, tokens)
    log = settings.data_dir / "runs" / run["run_id"] / "px4.log"
    log.parent.mkdir(parents=True)
    log.write_bytes(b"INFO  [commander] Takeoff detected\n")
    outside = tmp_path / "elsewhere.log"
    outside.write_text("x")
    with client.app.state.database.unit_of_work() as session:
        register_artifact(session, log, data_dir=settings.data_dir, media_type="text/plain")
        with pytest.raises(ValueError):
            register_artifact(session, outside, data_dir=settings.data_dir)
    artifact = export(client, tokens, run["run_id"]).json()["artifacts"][0]
    assert artifact["path"] == f"runs/{run['run_id']}/px4.log"
    assert artifact["size_bytes"] == 35
    assert artifact["sha256"] == hashlib.sha256(log.read_bytes()).hexdigest()


def test_secret_named_fields_are_redacted_in_event_payloads(client, tokens):
    run = start(client, tokens)
    with client.app.state.database.unit_of_work() as session:
        record_event(
            session,
            "ReportIngested",
            payload={
                "source": "feed",
                "api_key": "abc",
                "nested": [{"password": "p", "max_tokens": 10}],
            },
        )
    payload = export(client, tokens, run["run_id"]).json()["events"][-1]["payload"]
    assert payload == {
        "source": "feed",
        "api_key": "[REDACTED]",
        "nested": [{"password": "[REDACTED]", "max_tokens": 10}],
    }
    assert json.dumps(payload).count("[REDACTED]") == 2
