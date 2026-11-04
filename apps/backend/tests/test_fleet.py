"""UAV registry, telemetry freshness, availability and execution assignment (M1-FLT01)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from argus_backend.app import create_app
from argus_backend.cli import main as admin
from argus_backend.features.fleet.registry import (
    add_uav,
    assign_execution,
    release_execution,
    retire_uav,
)
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient

T0 = datetime(2026, 11, 4, 8, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def tokens(principals_file):
    store = PrincipalStore(principals_file)
    return {
        "operator": store.add(PrincipalKind.OPERATOR)[1],
        "agent": store.add(PrincipalKind.AGENT)[1],
        "uav-1": store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")[1],
        "uav-2": store.add(PrincipalKind.EXECUTOR, uav_id="uav-2")[1],
        "uav-3": store.add(PrincipalKind.EXECUTOR, uav_id="uav-3")[1],
    }


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def client(settings, tokens, clock):
    with TestClient(create_app(settings)) as test_client:
        test_client.app.state.clock = clock
        with test_client.app.state.database.unit_of_work() as session:
            add_uav(session, "uav-1", model="gz_x500", namespace="uav_1")
            add_uav(session, "uav-2", model="gz_x500", namespace="uav_2")
        yield test_client


def auth(tokens, who):
    return {"Authorization": f"Bearer {tokens[who]}"}


def report(sequence=1, **overrides):
    return {
        "sequence": sequence,
        "px4_timestamp_us": 12_000_000 + sequence * 1_000_000,
        "position": {"frame_id": "mission_enu", "east_m": 0.1, "north_m": -0.2, "up_m": 0.0},
        "speed_m_s": 0.0,
        "battery_pct": 97.5,
        "armed": False,
        "landed": True,
        "flight_mode": "POSCTL",
        "health_ok": True,
        "preflight_ok": True,
        "execution_id": None,
        **overrides,
    }


def send(client, tokens, uav="uav-1", who=None, **body):
    return client.post(
        f"/api/v1/executors/{uav}/telemetry", json=report(**body), headers=auth(tokens, who or uav)
    )


def status(client, tokens, uav="uav-1"):
    response = client.get(f"/api/v1/fleet/{uav}", headers=auth(tokens, "agent"))
    assert response.status_code == 200, response.text
    return response.json()


def test_fresh_healthy_landed_uav_is_available(client, tokens):
    ack = send(client, tokens)
    assert ack.status_code == 200
    assert ack.json() == {"accepted": True, "detail": "stored", "availability": "available"}
    view = status(client, tokens)
    assert view["availability"] == "available" and view["reasons"] == []
    assert view["fresh"] is True and view["age_s"] == 0
    assert view["battery_pct"] == 97.5 and view["position"]["frame_id"] == "mission_enu"
    assert view["px4_timestamp_us"] == 13_000_000


def test_telemetry_from_an_executor_updates_only_its_own_uav(client, tokens):
    other = send(client, tokens, uav="uav-2", who="uav-1")
    assert other.status_code == 403 and other.json()["reason"] == "wrong_principal"
    for who in ("operator", "agent"):
        refused = send(client, tokens, who=who)
        assert refused.status_code == 403 and refused.json()["reason"] == "missing_scope"
    unknown = send(client, tokens, uav="uav-3")
    assert unknown.status_code == 404 and unknown.json()["reason"] == "not_found"
    assert status(client, tokens, "uav-2")["availability"] == "unavailable"
    assert status(client, tokens, "uav-2")["reasons"] == ["no telemetry received"]


def test_freshness_is_explicit_not_inferred_from_http_success(client, tokens, clock):
    send(client, tokens)
    clock.advance(4.9)
    assert status(client, tokens)["fresh"] is True
    clock.advance(1.1)  # 6 s without a report; every HTTP call above still succeeded
    view = status(client, tokens)
    assert (view["fresh"], view["availability"]) == (False, "unavailable")
    assert view["age_s"] == 6.0 and view["reasons"] == ["stale: no telemetry for 6 s"]
    send(client, tokens, sequence=2)
    assert status(client, tokens)["availability"] == "available"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"health_ok": False}, "autopilot health check failing"),
        ({"preflight_ok": False}, "pre-flight checks failing"),
        ({"armed": True}, "not landed and disarmed"),
        (
            {
                "landed": False,
                "position": {"frame_id": "mission_enu", "east_m": 0, "north_m": 0, "up_m": 5},
            },
            "not landed and disarmed",
        ),
    ],
)
def test_health_and_flight_state_are_explicit(client, tokens, overrides, reason):
    ack = send(client, tokens, **overrides)
    assert ack.json()["availability"] == "unavailable"
    assert reason in status(client, tokens)["reasons"]


def test_older_reports_are_acknowledged_but_ignored(client, tokens):
    send(client, tokens, sequence=5, battery_pct=80)
    for sequence in (5, 3):
        ack = send(client, tokens, sequence=sequence, battery_pct=10, health_ok=False).json()
        assert ack["accepted"] is False and "ignored" in ack["detail"]
    view = status(client, tokens)
    assert (view["sequence"], view["battery_pct"], view["health_ok"]) == (5, 80, True)


def test_a_restarted_executor_is_accepted_once_the_old_report_is_stale(client, tokens, clock):
    # The reviewer's reproduction: 500 reports, 30 s of silence, executor restarts at 1.
    send(client, tokens, sequence=500)
    clock.advance(30)
    assert status(client, tokens)["reasons"] == ["stale: no telemetry for 30 s"]
    ack = send(client, tokens, sequence=1).json()
    assert ack["accepted"] is True and "restarted from 500" in ack["detail"]
    assert ack["availability"] == "available"
    view = status(client, tokens)
    assert (view["sequence"], view["fresh"]) == (1, True)
    # While the new baseline is fresh, a late lower report is still ignored.
    assert send(client, tokens, sequence=2).json()["accepted"] is True
    late = send(client, tokens, sequence=1).json()
    assert late["accepted"] is False and status(client, tokens)["sequence"] == 2


def test_one_active_execution_per_uav(client, tokens):
    first, second = uuid4(), uuid4()
    database = client.app.state.database
    with database.unit_of_work() as session:
        assign_execution(session, "uav-1", first)
    send(client, tokens, execution_id=str(first))
    view = status(client, tokens)
    assert view["availability"] == "busy" and view["assigned_execution_id"] == str(first)

    with pytest.raises(RejectionError) as busy, database.unit_of_work() as session:
        assign_execution(session, "uav-1", second)
    assert busy.value.status_code == 409 and "already has" in busy.value.result.detail
    with pytest.raises(RejectionError) as taken, database.unit_of_work() as session:
        assign_execution(session, "uav-2", first)
    assert "another UAV" in taken.value.result.detail
    with pytest.raises(ValueError), database.unit_of_work() as session:
        retire_uav(session, "uav-1")
    with pytest.raises(RejectionError), database.unit_of_work() as session:
        release_execution(session, "uav-1", second)

    with database.unit_of_work() as session:
        release_execution(session, "uav-1", first)
        assign_execution(session, "uav-1", second)
    assert status(client, tokens)["assigned_execution_id"] == str(second)


def test_assigned_and_reported_execution_mismatch_is_unavailable(client, tokens):
    assigned, reported = uuid4(), uuid4()
    with client.app.state.database.unit_of_work() as session:
        assign_execution(session, "uav-1", assigned)
    send(client, tokens, execution_id=str(reported))
    view = status(client, tokens)
    assert view["availability"] == "unavailable"
    assert view["reasons"] == [f"execution mismatch: assigned {assigned}, reported {reported}"]


def test_reported_execution_alone_makes_the_uav_busy(client, tokens):
    execution = uuid4()
    send(client, tokens, execution_id=str(execution), armed=True, landed=False)
    view = status(client, tokens)
    assert view["availability"] == "busy" and view["reported_execution_id"] == str(execution)


def test_views_carry_stable_run_uav_and_time_references(client, tokens, clock):
    send(client, tokens)
    board = client.get("/api/v1/fleet", headers=auth(tokens, "operator")).json()
    assert board["run_id"] is None and board["stale_after_s"] == 5.0
    assert board["generated_at"].startswith("2026-11-04T08:00:00")
    assert [u["uav_id"] for u in board["uavs"]] == ["uav-1", "uav-2"]
    assert board["uavs"][0]["telemetry_run_id"] is None

    run = client.post("/api/v1/runs", json={}, headers=auth(tokens, "operator")).json()
    clock.advance(1)
    send(client, tokens, sequence=2)
    board = client.get("/api/v1/fleet", headers=auth(tokens, "operator")).json()
    uav = board["uavs"][0]
    assert board["run_id"] == run["run_id"] and uav["telemetry_run_id"] == run["run_id"]
    assert uav["received_at"].startswith("2026-11-04T08:00:01")
    assert uav["px4_timestamp_us"] == 14_000_000 and uav["sequence"] == 2


def test_availability_changes_are_logged_in_the_active_run(client, tokens, clock):
    run = client.post("/api/v1/runs", json={}, headers=auth(tokens, "operator")).json()
    send(client, tokens, sequence=1)
    send(client, tokens, sequence=2)  # unchanged: no new event
    send(client, tokens, sequence=3, preflight_ok=False)
    clock.advance(10)
    send(client, tokens, sequence=4)
    exported = client.get(
        f"/api/v1/runs/{run['run_id']}/export", headers=auth(tokens, "operator")
    ).json()
    changes = [e for e in exported["events"] if e["event_type"] == "UavAvailabilityChanged"]
    assert [(e["payload"]["from"], e["payload"]["to"]) for e in changes] == [
        (None, "available"),
        ("available", "unavailable"),
        ("unavailable", "available"),
    ]
    assert changes[1]["payload"]["reasons"] == ["pre-flight checks failing"]
    assert changes[0]["sim_time_ns"] == 13_000_000_000


def test_retired_uavs_leave_the_board_and_cannot_report(client, tokens):
    with client.app.state.database.unit_of_work() as session:
        retire_uav(session, "uav-2")
    board = client.get("/api/v1/fleet", headers=auth(tokens, "agent")).json()
    assert [u["uav_id"] for u in board["uavs"]] == ["uav-1"]
    assert send(client, tokens, uav="uav-2").status_code == 404


def test_admin_cli_registers_lists_and_retires_uavs(monkeypatch, capsys, settings):
    monkeypatch.setenv("ARGUS_DATABASE_URL", settings.database_url)
    assert admin(["uavs", "add", "uav-1", "--model", "gz_x500", "--namespace", "uav_1"]) == 0
    assert "registered uav-1" in capsys.readouterr().out
    assert admin(["uavs", "add", "uav-1", "--model", "gz_x500", "--namespace", "uav_1"]) == 2
    assert "already registered" in capsys.readouterr().err
    assert admin(["uavs", "add", "UAV 9", "--model", "x", "--namespace", "y"]) == 2
    capsys.readouterr()
    assert admin(["uavs", "list"]) == 0
    assert "uav-1" in capsys.readouterr().out
    assert admin(["uavs", "retire", "uav-1"]) == 0
    capsys.readouterr()
    assert admin(["uavs", "list"]) == 0
    assert capsys.readouterr().out == ""
    assert admin(["uavs", "list", "--all"]) == 0
    assert "retired" in capsys.readouterr().out
    # Adding a retired UAV again returns it to service (a mistaken retire is recoverable).
    assert admin(["uavs", "add", "uav-1", "--model", "gz_x500", "--namespace", "uav_1"]) == 0
    capsys.readouterr()
    assert admin(["uavs", "list"]) == 0
    assert "uav-1" in capsys.readouterr().out


def test_admin_cli_refuses_an_unmigrated_database(monkeypatch, capsys, database_url):
    monkeypatch.setenv("ARGUS_DATABASE_URL", database_url)
    assert admin(["uavs", "list"]) == 2
    assert "not initialized" in capsys.readouterr().err
