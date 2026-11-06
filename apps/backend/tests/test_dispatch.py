"""Approval, dispatch, claim, executor events, uncertainty and reconciliation (M1-MIS02).

These are controlled-adapter checks: HTTP calls stand in for the ROS 2 executor (M1-EXE01).
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from argus_backend.app import create_app
from argus_backend.features.fleet.registry import add_uav
from argus_backend.infrastructure.auth import PrincipalStore
from argus_contracts import ExecutionCommand, PrincipalKind
from fastapi.testclient import TestClient
from reports_support import REPORT_ID, seed_report

T0 = datetime(2026, 11, 4, 8, 0, tzinfo=UTC)
LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}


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
    }


@pytest.fixture
def clock():
    return Clock()


def start(settings, clock, *, register=True):
    client = TestClient(create_app(settings))
    client.__enter__()
    client.app.state.clock = clock
    if register:
        with client.app.state.database.unit_of_work() as session:
            add_uav(session, "uav-1", model="gz_x500", namespace="uav_1")
            add_uav(session, "uav-2", model="gz_x500", namespace="uav_2")
    return client


@pytest.fixture
def client(settings, tokens, clock):
    client = start(settings, clock)
    client.run = post(client, tokens, "operator", "/api/v1/runs", {"label": "dispatch"}).json()
    seed_report(client.app)
    client.sequence = {"uav-1": 0, "uav-2": 0}
    yield client
    client.__exit__(None, None, None)


def auth(tokens, who):
    return {"Authorization": f"Bearer {tokens[who]}"}


def post(client, tokens, who, path, body=None):
    return client.post(path, json=body or {}, headers=auth(tokens, who))


def get(client, tokens, path):
    response = client.get(path, headers=auth(tokens, "operator"))
    assert response.status_code == 200, response.text
    return response.json()


def telemetry(client, tokens, uav="uav-1", **overrides):
    client.sequence[uav] += 1
    body = {
        "sequence": client.sequence[uav],
        "px4_timestamp_us": client.sequence[uav] * 1_000_000,
        "position": {"frame_id": "mission_enu", "east_m": 0.1, "north_m": -0.2, "up_m": 0.0},
        "speed_m_s": 0.0,
        "battery_pct": 97.5,
        "armed": False,
        "landed": True,
        "flight_mode": "POSCTL",
        "health_ok": True,
        "preflight_ok": True,
        "execution_id": None,
    } | overrides
    response = post(client, tokens, uav, f"/api/v1/executors/{uav}/telemetry", body)
    assert response.status_code == 200, response.text


def propose(client, tokens, **limits):
    body = {
        "schema_version": 1,
        "proposal_id": str(uuid4()),
        "objective": "Search demo zone A",
        "zone_id": "demo-zone-a",
        "eligible_uav_ids": ["uav-1"],
        "requested_task_classes": ["zone_survey"],
        "requested_limits": LIMITS | limits,
        "source_report_ids": [str(REPORT_ID)],
        "rationale": "Synthetic report.",
        "proposed_at": "2026-11-04T08:00:00Z",
    }
    response = post(client, tokens, "agent", "/api/v1/missions/proposals", body)
    assert response.status_code == 201, response.text
    return response.json()


def approve(client, tokens, mission, who="operator", **overrides):
    revision = mission["revisions"][-1]
    body = {
        "expected_revision": revision["revision"],
        "authorization_hash": revision["authorization_hash"],
    } | overrides
    return post(client, tokens, who, f"/api/v1/missions/{mission['mission_id']}/approve", body)


def dispatch(client, tokens, mission, who="operator", expected=None):
    body = {"expected_revision": expected or mission["current_revision"]}
    return post(client, tokens, who, f"/api/v1/missions/{mission['mission_id']}/dispatch", body)


def claim(client, tokens, uav="uav-1", who=None):
    response = post(client, tokens, who or uav, f"/api/v1/executors/{uav}/commands/claim")
    return response


def event(client, tokens, execution_id, state, *, uav="uav-1", who=None, event_id=None, **extra):
    body = {
        "metadata": {
            "schema_version": 1,
            "event_id": event_id or str(uuid4()),
            "run_id": client.run["run_id"],
            "producer_id": uav,
            "sequence": 1,
            "simulation_time_ns": 5_000_000_000,
            "recorded_at": "2026-11-04T08:00:00Z",
        },
        "execution_id": str(execution_id),
        "uav_id": uav,
        "state": state,
    } | extra
    return post(client, tokens, who or uav, f"/api/v1/executions/{execution_id}/events", body)


def mission_of(client, tokens, mission):
    return get(client, tokens, f"/api/v1/missions/{mission['mission_id']}")


def dispatched(client, tokens):
    """A fresh, approved and dispatched mission; returns (mission view, execution view)."""

    telemetry(client, tokens)
    mission = propose(client, tokens)
    assert approve(client, tokens, mission).status_code == 200
    response = dispatch(client, tokens, mission)
    assert response.status_code == 200, response.text
    view = response.json()
    return view, view["executions"][0]


def run_events(client, tokens):
    export = get(client, tokens, f"/api/v1/runs/{client.run['run_id']}/export")
    return export


# --- approval ------------------------------------------------------------------------------


def test_only_the_operator_approves_and_dispatches(client, tokens):
    telemetry(client, tokens)
    mission = propose(client, tokens)
    for who in ("agent", "uav-1"):
        response = approve(client, tokens, mission, who=who)
        assert response.status_code == 403 and response.json()["reason"] == "missing_scope"
    assert approve(client, tokens, mission).status_code == 200
    for who in ("agent", "uav-1"):
        response = dispatch(client, tokens, mission, who=who)
        assert response.status_code == 403 and response.json()["reason"] == "missing_scope"


def test_approval_binds_the_reviewed_revision_and_hash(client, tokens):
    mission = propose(client, tokens)
    wrong_hash = approve(client, tokens, mission, authorization_hash="sha256:" + "0" * 64)
    assert wrong_hash.status_code == 409 and wrong_hash.json()["reason"] == "hash_mismatch"
    stale = approve(client, tokens, mission, expected_revision=2)
    assert stale.status_code == 409 and stale.json()["reason"] == "stale_revision"

    approved = approve(client, tokens, mission).json()
    assert approved["status"] == "approved"
    assert approved["approval"]["revision"] == 1
    assert (
        approved["approval"]["authorization_hash"] == mission["revisions"][0]["authorization_hash"]
    )
    again = approve(client, tokens, approved)
    assert again.status_code == 409 and again.json()["reason"] == "invalid_transition"


@pytest.mark.parametrize("action", ["modify", "defer", "reject"])
def test_any_review_of_an_approved_mission_cancels_the_approval(client, tokens, action):
    telemetry(client, tokens)
    mission = propose(client, tokens)
    approved = approve(client, tokens, mission).json()
    extra = {}
    if action == "modify":
        extra["mission"] = {
            "objective": "revised",
            "zone_id": "demo-zone-a",
            "uav_ids": ["uav-1"],
            "task_classes": ["zone_survey"],
            "limits": LIMITS | {"max_altitude_m": 5},
        }
    response = post(
        client,
        tokens,
        "operator",
        f"/api/v1/missions/{mission['mission_id']}/review",
        {"action": action, "expected_revision": 1} | extra,
    )
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["approval"] is None
    assert view["status"] == {"modify": "pending_review", "defer": "deferred"}.get(
        action, "rejected"
    )
    refused = dispatch(client, tokens, view)
    assert refused.status_code == 409 and refused.json()["reason"] == "invalid_transition"
    if action == "defer":  # reopened: the old approval does not come back
        reopened = post(
            client,
            tokens,
            "operator",
            f"/api/v1/missions/{mission['mission_id']}/review",
            {"action": "reopen", "expected_revision": 1},
        ).json()
        assert reopened["status"] == "pending_review" and reopened["approval"] is None
        assert approve(client, tokens, reopened).status_code == 200
    assert approved["approval"]["approval_id"]


# --- dispatch ------------------------------------------------------------------------------


def test_dispatch_rechecks_current_conditions(client, tokens):
    mission = propose(client, tokens)
    unapproved = dispatch(client, tokens, mission)
    assert unapproved.status_code == 409 and unapproved.json()["reason"] == "invalid_transition"
    approve(client, tokens, mission)
    no_telemetry = dispatch(client, tokens, mission)
    assert no_telemetry.status_code == 409 and no_telemetry.json()["reason"] == "not_ready"
    assert "telemetry_stale" in no_telemetry.json()["detail"]
    telemetry(client, tokens, battery_pct=20.0)
    low = dispatch(client, tokens, mission)
    assert low.status_code == 409 and "battery_low" in low.json()["detail"]
    telemetry(client, tokens)
    stale = dispatch(client, tokens, mission, expected=2)
    assert stale.status_code == 409 and stale.json()["reason"] == "stale_revision"
    assert mission_of(client, tokens, mission)["executions"] == []


def test_dispatch_persists_one_command_and_reserves_the_uav(client, tokens):
    view, execution = dispatched(client, tokens)
    assert view["status"] == "dispatched"
    assert execution["state"] == "queued" and execution["uav_id"] == "uav-1"
    assert execution["route_hash"] == view["revisions"][-1]["route_hash"]
    assert execution["expires_at"] == "2026-11-04T08:10:00Z"
    fleet = get(client, tokens, "/api/v1/fleet/uav-1")
    assert fleet["availability"] == "busy"
    assert fleet["assigned_execution_id"] == execution["execution_id"]

    again = dispatch(client, tokens, view)
    assert again.status_code == 409 and execution["execution_id"] in again.json()["detail"]
    review = post(
        client,
        tokens,
        "operator",
        f"/api/v1/missions/{view['mission_id']}/review",
        {"action": "reject", "expected_revision": 1},
    )
    assert review.status_code == 409 and review.json()["reason"] == "invalid_transition"


# --- claim and events ----------------------------------------------------------------------


def test_repeated_claims_return_the_same_command(client, tokens):
    view, execution = dispatched(client, tokens)
    first = claim(client, tokens).json()
    second = claim(client, tokens).json()
    command = ExecutionCommand.model_validate(first["command"])
    assert first["command"] == second["command"]
    assert str(command.execution_id) == execution["execution_id"]
    assert second["claim_count"] == 2 and first["run_id"] == client.run["run_id"]
    route = view["revisions"][-1]["route"]
    assert [w["position"] for w in first["command"]["plan"]["waypoints"]] == [
        w["position"] for w in route["waypoints"]
    ]
    assert command.plan.cruise_speed_m_s == route["cruise_speed_m_s"]
    assert command.authorization_hash == view["approval"]["authorization_hash"]
    # Other UAVs have no work and cannot claim for uav-1.
    assert claim(client, tokens, "uav-2").json() == {
        "command": None,
        "state": None,
        "run_id": None,
        "claim_count": 0,
        "abort": None,
    }
    wrong = claim(client, tokens, "uav-1", who="uav-2")
    assert wrong.status_code == 403 and wrong.json()["reason"] == "wrong_principal"


def test_receipt_progress_and_completion(client, tokens):
    view, execution = dispatched(client, tokens)
    execution_id = execution["execution_id"]
    claim(client, tokens)
    wrong = event(client, tokens, execution_id, "received", uav="uav-2")
    assert wrong.status_code == 403 and wrong.json()["reason"] == "wrong_principal"
    skipped = event(client, tokens, execution_id, "started")
    assert skipped.status_code == 409 and skipped.json()["reason"] == "invalid_transition"

    receipt_id = str(uuid4())
    assert (
        event(client, tokens, execution_id, "received", event_id=receipt_id).json()["state"]
        == "received"
    )
    repeat = event(client, tokens, execution_id, "received", event_id=receipt_id)
    assert repeat.status_code == 200 and repeat.json()["state"] == "received"
    conflict = event(client, tokens, execution_id, "started", event_id=receipt_id)
    assert conflict.status_code == 409 and conflict.json()["reason"] == "duplicate"

    telemetry(client, tokens, armed=True, landed=False, execution_id=execution_id)
    assert event(client, tokens, execution_id, "started").json()["state"] == "started"
    done = event(client, tokens, execution_id, "completed").json()
    assert done["state"] == "completed"
    after = event(client, tokens, execution_id, "failed", failure_reason="late")
    assert after.status_code == 409

    final = mission_of(client, tokens, view)
    assert final["status"] == "completed"
    assert get(client, tokens, "/api/v1/fleet/uav-1")["assigned_execution_id"] is None
    assert dispatch(client, tokens, final).status_code == 409  # completed is final


def test_failure_allows_an_explicit_redispatch_with_a_new_execution(client, tokens, clock):
    view, execution = dispatched(client, tokens)
    claim(client, tokens)
    event(client, tokens, execution["execution_id"], "received")
    event(client, tokens, execution["execution_id"], "failed", failure_reason="arming refused")
    assert mission_of(client, tokens, view)["status"] == "approved"
    clock.advance(1)
    telemetry(client, tokens)
    again = dispatch(client, tokens, view).json()
    ids = [e["execution_id"] for e in again["executions"]]
    assert len(ids) == 2 and ids[1] == execution["execution_id"] and ids[0] != ids[1]
    assert again["executions"][1]["outcome_detail"] == "arming refused"


# --- uncertainty, expiry and reconciliation ------------------------------------------------


def test_lost_receipt_becomes_uncertain_and_reconciles(client, tokens, clock):
    view, execution = dispatched(client, tokens)
    execution_id = execution["execution_id"]
    claim(client, tokens)
    clock.advance(31)
    telemetry(client, tokens)
    current = mission_of(client, tokens, view)
    assert current["executions"][0]["state"] == "uncertain"
    assert "no receipt" in current["executions"][0]["uncertain_reason"]
    assert current["status"] == "dispatched"
    blocked = dispatch(client, tokens, current)
    assert blocked.status_code == 409 and "uncertain" in blocked.json()["detail"]
    # The executor still has it: the same command comes back, then its receipt resolves it.
    assert claim(client, tokens).json()["command"]["execution_id"] == execution_id
    resolved = event(client, tokens, execution_id, "received").json()
    assert resolved["state"] == "received" and resolved["uncertain_reason"] is None


def test_stale_telemetry_in_flight_is_uncertain_until_it_returns(client, tokens, clock):
    view, execution = dispatched(client, tokens)
    execution_id = execution["execution_id"]
    claim(client, tokens)
    event(client, tokens, execution_id, "received")
    event(client, tokens, execution_id, "started")
    telemetry(client, tokens, armed=True, landed=False, execution_id=execution_id)
    clock.advance(6)
    assert mission_of(client, tokens, view)["executions"][0]["state"] == "uncertain"
    telemetry(client, tokens, armed=True, landed=False, execution_id=execution_id)
    restored = mission_of(client, tokens, view)["executions"][0]
    assert restored["state"] == "started" and restored["uncertain_reason"] is None
    names = [e["event_type"] for e in run_events(client, tokens)["events"]]
    assert names.count("ExecutionUncertain") == 1 and names.count("ExecutionRestored") == 1


def test_unclaimed_commands_expire_and_are_never_handed_out(client, tokens, clock):
    view, execution = dispatched(client, tokens)
    clock.advance(600)
    assert claim(client, tokens).json()["command"] is None
    expired = mission_of(client, tokens, view)
    assert expired["executions"][0]["state"] == "failed"
    assert expired["executions"][0]["outcome_detail"] == "expired before claim"
    assert expired["status"] == "approved"
    assert get(client, tokens, "/api/v1/fleet/uav-1")["assigned_execution_id"] is None


def test_the_mission_list_and_fleet_board_derive_expiry(client, tokens, clock):
    view, execution = dispatched(client, tokens)
    clock.advance(601)
    telemetry(client, tokens)
    # Nobody opens the mission: the list and the board alone must show the expiry.
    uav = get(client, tokens, "/api/v1/fleet")["uavs"][0]
    assert uav["assigned_execution_id"] is None and uav["availability"] == "available"
    listed = get(client, tokens, "/api/v1/missions")
    assert [m["status"] for m in listed] == ["approved"]
    assert mission_of(client, tokens, view)["executions"][0]["state"] == "failed"


def test_approval_and_review_times_follow_the_app_clock(client, tokens, clock):
    telemetry(client, tokens)
    mission = propose(client, tokens)
    approved = approve(client, tokens, mission).json()
    assert approved["approval"]["approved_at"] == "2026-11-04T08:00:00Z"
    clock.advance(60)
    deferred = post(
        client,
        tokens,
        "operator",
        f"/api/v1/missions/{mission['mission_id']}/review",
        {"action": "defer", "expected_revision": 1, "note": "later"},
    ).json()
    assert deferred["approval"] is None
    assert deferred["decisions"][-1]["decided_at"] == "2026-11-04T08:01:00Z"


def test_a_late_receipt_does_not_undo_progress(client, tokens, clock):
    view, execution = dispatched(client, tokens)
    execution_id = execution["execution_id"]
    claim(client, tokens)
    event(client, tokens, execution_id, "received")
    event(client, tokens, execution_id, "started")
    clock.advance(6)  # telemetry stale in flight → uncertain (from started)
    assert mission_of(client, tokens, view)["executions"][0]["state"] == "uncertain"
    late = str(uuid4())
    response = event(client, tokens, execution_id, "received", event_id=late)
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "started"
    again = event(client, tokens, execution_id, "received", event_id=late)
    assert again.status_code == 200 and again.json()["state"] == "started"  # applied once
    assert event(client, tokens, execution_id, "completed").json()["state"] == "completed"


def test_another_missions_expired_command_frees_the_uav(client, tokens, clock):
    first, execution = dispatched(client, tokens)  # never claimed: the executor is down
    second = propose(client, tokens)
    assert approve(client, tokens, second).status_code == 200
    clock.advance(601)
    telemetry(client, tokens)
    assert mission_of(client, tokens, second)["readiness"]["ready"] is True  # nobody read first
    response = dispatch(client, tokens, second)
    assert response.status_code == 200, response.text
    assert response.json()["executions"][0]["execution_id"] != execution["execution_id"]
    expired = mission_of(client, tokens, first)
    assert expired["executions"][0]["outcome_detail"] == "expired before claim"
    assert expired["status"] == "approved"


def test_operator_resolves_only_when_the_uav_is_idle(client, tokens, clock):
    view, execution = dispatched(client, tokens)
    execution_id = execution["execution_id"]
    claim(client, tokens)
    clock.advance(31)  # lost receipt → uncertain
    path = f"/api/v1/executions/{execution_id}/resolve"
    body = {"state": "failed", "note": "executor never journaled it"}
    stale = post(client, tokens, "operator", path, body)
    assert stale.status_code == 409 and "not fresh" in stale.json()["detail"]
    telemetry(client, tokens, armed=True, landed=False)
    airborne = post(client, tokens, "operator", path, body)
    assert airborne.status_code == 409 and "landed" in airborne.json()["detail"]
    telemetry(client, tokens, execution_id=execution_id)
    reporting = post(client, tokens, "operator", path, body)
    assert reporting.status_code == 409 and "reports execution" in reporting.json()["detail"]
    assert post(client, tokens, "agent", path, body).status_code == 403

    telemetry(client, tokens)
    resolved = post(client, tokens, "operator", path, body)
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["state"] == "failed"
    assert resolved.json()["outcome_detail"] == "executor never journaled it"
    assert mission_of(client, tokens, view)["status"] == "approved"
    reconciled = [
        e for e in run_events(client, tokens)["events"] if e["event_type"] == "ExecutionReconciled"
    ]
    assert reconciled[0]["payload"]["evidence"]["landed"] is True


# --- restart, runs and audit ---------------------------------------------------------------


def test_restart_keeps_the_execution_and_claim_returns_it(settings, tokens, clock, client):
    view, execution = dispatched(client, tokens)
    claim(client, tokens)
    client.__exit__(None, None, None)

    restarted = start(settings, clock, register=False)
    try:
        again = post(restarted, tokens, "uav-1", "/api/v1/executors/uav-1/commands/claim").json()
        assert again["command"]["execution_id"] == execution["execution_id"]
        assert again["claim_count"] == 2
    finally:
        restarted.__exit__(None, None, None)
    client.__enter__()  # let the fixture close it again
    client.app.state.clock = clock


def test_a_run_cannot_end_while_an_execution_is_open(client, tokens):
    view, execution = dispatched(client, tokens)
    end = f"/api/v1/runs/{client.run['run_id']}/end"
    refused = post(client, tokens, "operator", end)
    assert refused.status_code == 409 and execution["execution_id"] in refused.json()["detail"]
    claim(client, tokens)
    event(client, tokens, execution["execution_id"], "received")
    abort = post(
        client, tokens, "operator", f"/api/v1/executions/{execution['execution_id']}/abort"
    )
    assert abort.status_code == 200, abort.text
    event(client, tokens, execution["execution_id"], "aborted")
    assert post(client, tokens, "operator", end).status_code == 200


def test_the_run_export_holds_the_whole_authorization_chain(client, tokens):
    view, execution = dispatched(client, tokens)
    execution_id = execution["execution_id"]
    claim(client, tokens)
    event(client, tokens, execution_id, "received")
    telemetry(client, tokens, armed=True, landed=False, execution_id=execution_id)
    event(client, tokens, execution_id, "started")
    event(client, tokens, execution_id, "completed")
    export = run_events(client, tokens)
    chain = [
        e["event_type"]
        for e in export["events"]
        if e["event_type"].startswith(("Mission", "Execution"))
    ]
    assert chain == [
        "MissionProposed",
        "MissionApproved",
        "ExecutionQueued",
        "ExecutionClaimed",
        "ExecutionAccepted",
        "ExecutionStarted",
        "ExecutionCompleted",
    ]
    correlation = export["missions"][view["mission_id"]]
    assert correlation["approval_ids"] == [view["approval"]["approval_id"]]
    assert correlation["execution_ids"] == [execution_id]
    assert correlation["plan_ids"] == [execution["plan_id"]]


def test_concurrent_dispatches_create_one_execution(client, tokens):
    import threading

    telemetry(client, tokens)
    mission = propose(client, tokens)
    approve(client, tokens, mission)
    barrier = threading.Barrier(2, timeout=10)
    results = []

    def click():
        barrier.wait()
        results.append(dispatch(client, tokens, mission))

    threads = [threading.Thread(target=click) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(r.status_code for r in results) == [200, 409]
    assert len(mission_of(client, tokens, mission)["executions"]) == 1


# --- operator abort (M1-EXE01) --------------------------------------------------------------


def abort(client, tokens, execution_id, who="operator", **body):
    return post(client, tokens, who, f"/api/v1/executions/{execution_id}/abort", body)


def test_the_command_carries_the_approved_interruption_policy(client, tokens):
    view, execution = dispatched(client, tokens)
    command = ExecutionCommand.model_validate(claim(client, tokens).json()["command"])
    envelope = view["revisions"][-1]["envelope"]
    assert command.interruption_policy.value == envelope["interruption_policy"]


def test_abort_before_any_claim_ends_the_execution_at_once(client, tokens):
    view, execution = dispatched(client, tokens)
    response = abort(client, tokens, execution["execution_id"], action="land_here")
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "aborted" and response.json()["abort"] is None
    mission = get(client, tokens, f"/api/v1/missions/{view['mission_id']}")
    assert mission["status"] == "approved"
    assert get(client, tokens, "/api/v1/fleet/uav-1")["assigned_execution_id"] is None
    assert claim(client, tokens).json()["command"] is None
    events = [
        e for e in run_events(client, tokens)["events"] if e["event_type"] == "ExecutionAborted"
    ]
    assert events[0]["payload"]["action"] == "land_here"
    assert events[0]["payload"]["delivered"] is False


def test_abort_in_flight_is_delivered_with_the_claim(client, tokens):
    view, execution = dispatched(client, tokens)
    execution_id = execution["execution_id"]
    claim(client, tokens)
    event(client, tokens, execution_id, "received")
    telemetry(client, tokens, armed=True, landed=False, execution_id=execution_id)
    event(client, tokens, execution_id, "started")
    # Only an operator may abort, and the executor may not claim an abort it was not given.
    assert abort(client, tokens, execution_id, who="agent").status_code == 403
    assert abort(client, tokens, execution_id, who="uav-1").status_code == 403
    refused = event(client, tokens, execution_id, "aborted")
    assert refused.status_code == 409 and refused.json()["reason"] == "invalid_transition"

    requested = abort(client, tokens, execution_id, note="smoke seen")
    assert requested.status_code == 200
    assert requested.json()["state"] == "started"
    assert requested.json()["abort"]["action"] == "return_home"
    first_requested_at = requested.json()["abort"]["requested_at"]
    assert claim(client, tokens).json()["abort"]["action"] == "return_home"
    # Escalation to land_here updates the order; the original request time is kept.
    escalated = abort(client, tokens, execution_id, action="land_here").json()["abort"]
    assert escalated == {"action": "land_here", "requested_at": first_requested_at}
    assert abort(client, tokens, execution_id, action="land_here").status_code == 200
    # A landing in place cannot be turned back into a return home.
    downgrade = abort(client, tokens, execution_id, action="return_home")
    assert downgrade.status_code == 409 and downgrade.json()["reason"] == "invalid_transition"
    assert claim(client, tokens).json()["abort"]["action"] == "land_here"

    done = event(client, tokens, execution_id, "aborted")
    assert done.status_code == 200 and done.json()["abort"] is None
    assert get(client, tokens, f"/api/v1/missions/{view['mission_id']}")["status"] == "approved"
    again = abort(client, tokens, execution_id)
    assert again.status_code == 409 and again.json()["reason"] == "invalid_transition"
    chain = [e["event_type"] for e in run_events(client, tokens)["events"]]
    assert chain.count("ExecutionAbortRequested") == 2
    assert chain[-1] == "ExecutionAborted"


def test_abort_after_a_claim_waits_for_the_executor(client, tokens):
    view, execution = dispatched(client, tokens)
    claim(client, tokens)  # the executor may already hold it
    response = abort(client, tokens, execution["execution_id"]).json()
    assert response["state"] == "queued" and response["abort"]["action"] == "return_home"
    delivered = claim(client, tokens).json()
    assert delivered["command"]["execution_id"] == execution["execution_id"]
    assert delivered["abort"]["action"] == "return_home"
    event(client, tokens, execution["execution_id"], "received")
    assert event(client, tokens, execution["execution_id"], "aborted").status_code == 200
