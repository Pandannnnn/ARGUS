"""Mission proposals, manual missions and review revisions over HTTP (M1-MIS01)."""

import threading
import time
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from argus_backend.app import create_app
from argus_backend.features.missions import proposals
from argus_backend.features.missions import review as review_module
from argus_backend.infrastructure.auth import PrincipalStore
from argus_contracts import MissionRevision, PrincipalKind
from fastapi.testclient import TestClient
from reports_support import REPORT_ID, seed_report

LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}


@pytest.fixture
def tokens(principals_file):
    store = PrincipalStore(principals_file)
    issued = {}
    for kind in PrincipalKind:
        uav = "uav-1" if kind is PrincipalKind.EXECUTOR else None
        issued[kind.value] = store.add(kind, uav_id=uav)[1]
    return issued


@pytest.fixture
def client(settings, tokens):
    with TestClient(create_app(settings)) as test_client:
        test_client.post(
            "/api/v1/runs", json={"label": "missions"}, headers=auth(tokens, "operator")
        )
        seed_report(test_client.app)
        yield test_client


def auth(tokens, kind):
    return {"Authorization": f"Bearer {tokens[kind]}"}


def proposal(**overrides):
    return {
        "schema_version": 1,
        "proposal_id": str(uuid4()),
        "objective": "Search demo zone A for stranded persons",
        "zone_id": "demo-zone-a",
        "eligible_uav_ids": ["uav-1"],
        "requested_task_classes": ["zone_survey"],
        "requested_limits": LIMITS,
        "source_report_ids": [str(REPORT_ID)],
        "rationale": "Synthetic report places people inside zone A.",
        "proposed_at": "2026-11-04T08:00:00Z",
        **overrides,
    }


def spec(**overrides):
    return {
        "objective": "Operator survey of zone A",
        "zone_id": "demo-zone-a",
        "uav_ids": ["uav-1"],
        "task_classes": ["zone_survey"],
        "limits": LIMITS,
        **overrides,
    }


def propose(client, tokens, body=None):
    response = client.post(
        "/api/v1/missions/proposals", json=body or proposal(), headers=auth(tokens, "agent")
    )
    assert response.status_code == 201, response.text
    return response.json()


def review(client, tokens, target, action, expected=None, kind="operator", **extra):
    return client.post(
        f"/api/v1/missions/{target['mission_id']}/review",
        json={
            "action": action,
            "expected_revision": expected or target["current_revision"],
            **extra,
        },
        headers=auth(tokens, kind),
    )


def test_agent_proposal_enters_review_as_revision_one(client, tokens):
    body = proposal()
    mission = propose(client, tokens, body)
    assert (mission["origin"], mission["status"], mission["current_revision"]) == (
        "agent",
        "pending_review",
        1,
    )
    assert mission["proposal_id"] == body["proposal_id"]
    assert mission["rationale"] == body["rationale"]
    assert mission["source_report_ids"] == body["source_report_ids"]
    revision = mission["revisions"][0]
    envelope = revision["envelope"]
    assert envelope["interruption_policy"] == "complete_approved_route"
    assert envelope["zone"]["polygon_m"] == [[-10, -10], [10, -10], [10, 10], [-10, 10]]
    # The stored revision satisfies the shared contract, including its authorization hash.
    MissionRevision.model_validate(
        {
            "schema_version": 1,
            "mission_id": mission["mission_id"],
            "revision_id": revision["revision_id"],
            "revision": 1,
            "envelope": envelope,
            "authorization_hash": revision["authorization_hash"],
        }
    )


def test_manual_and_agent_missions_share_one_lifecycle(client, tokens):
    agent = propose(client, tokens)
    manual = client.post(
        "/api/v1/missions/manual",
        json=spec(interruption_policy="return_to_launch", note="operator request"),
        headers=auth(tokens, "operator"),
    )
    assert manual.status_code == 201, manual.text
    manual = manual.json()
    assert manual["origin"] == "manual" and manual["source_report_ids"] == []
    assert manual["status"] == agent["status"] == "pending_review"
    assert manual["revisions"][0]["envelope"]["interruption_policy"] == "return_to_launch"
    listed = client.get("/api/v1/missions", headers=auth(tokens, "agent")).json()
    assert [m["origin"] for m in listed] == ["agent", "manual"]
    # Both go through the same review transitions.
    for mission in (agent, manual):
        assert review(client, tokens, mission, "defer").json()["status"] == "deferred"


def test_exact_repeat_returns_the_existing_mission(client, tokens):
    body = proposal()
    first = propose(client, tokens, body)
    repeat = client.post("/api/v1/missions/proposals", json=body, headers=auth(tokens, "agent"))
    assert repeat.status_code == 200 and repeat.json()["mission_id"] == first["mission_id"]
    changed = client.post(
        "/api/v1/missions/proposals",
        json={**body, "objective": "Something else"},
        headers=auth(tokens, "agent"),
    )
    assert changed.status_code == 409 and changed.json()["reason"] == "duplicate"
    assert len(client.get("/api/v1/missions", headers=auth(tokens, "operator")).json()) == 1


@pytest.mark.parametrize(
    ("overrides", "detail"),
    [
        ({"zone_id": "unknown-zone"}, "unknown zone"),
        ({"eligible_uav_ids": ["uav-2"]}, "uav-2 may not fly demo-zone-a"),
        ({"requested_limits": {**LIMITS, "max_altitude_m": 30}}, "max_altitude_m above 10"),
        ({"requested_limits": {**LIMITS, "max_speed_m_s": 5}}, "max_speed_m_s above 3"),
        ({"requested_limits": {**LIMITS, "min_altitude_m": 1}}, "min_altitude_m below 3"),
        (
            {"requested_limits": {**LIMITS, "max_duration_sim_s": 900}},
            "max_duration_sim_s above 600",
        ),
    ],
)
def test_proposals_outside_the_zone_catalog_are_refused(client, tokens, overrides, detail):
    response = client.post(
        "/api/v1/missions/proposals", json=proposal(**overrides), headers=auth(tokens, "agent")
    )
    assert response.status_code == 422
    assert response.json()["reason"] == "out_of_envelope" and detail in response.json()["detail"]
    assert client.get("/api/v1/missions", headers=auth(tokens, "operator")).json() == []


def test_modify_creates_a_new_revision_and_keeps_the_old_one(client, tokens):
    mission = propose(client, tokens)
    original = mission["revisions"][0]
    modified = review(
        client,
        tokens,
        mission,
        "modify",
        mission=spec(
            limits={**LIMITS, "max_altitude_m": 5}, interruption_policy="return_to_launch"
        ),
        note="lower ceiling",
    ).json()
    assert modified["current_revision"] == 2 and modified["status"] == "pending_review"
    first, second = modified["revisions"]
    assert first == original  # prior evidence is unchanged
    assert second["revision"] == 2
    assert second["authorization_hash"] != first["authorization_hash"]
    assert second["envelope"]["limits"]["max_altitude_m"] == 5
    assert modified["decisions"][0]["action"] == "modify"
    assert modified["decisions"][0]["note"] == "lower ceiling"

    unchanged = review(
        client,
        tokens,
        modified,
        "modify",
        mission=spec(
            limits={**LIMITS, "max_altitude_m": 5}, interruption_policy="return_to_launch"
        ),
    )
    assert unchanged.status_code == 409 and unchanged.json()["reason"] == "invalid_transition"
    over_cap = review(
        client, tokens, modified, "modify", mission=spec(limits={**LIMITS, "max_speed_m_s": 9})
    )
    assert over_cap.status_code == 422 and over_cap.json()["reason"] == "out_of_envelope"
    missing = review(client, tokens, modified, "modify")
    assert missing.status_code == 422 and missing.json()["reason"] == "malformed"


def test_stale_and_concurrent_reviews_get_an_explicit_conflict(client, tokens):
    mission = propose(client, tokens)
    # Two operators both loaded revision 1; the first modification wins.
    first = review(client, tokens, mission, "modify", expected=1, mission=spec(objective="first"))
    second = review(client, tokens, mission, "modify", expected=1, mission=spec(objective="second"))
    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json() == {
        "schema_version": 1,
        "reason": "stale_revision",
        "detail": "the mission changed since it was reviewed; reload it",
        "expected_revision": 1,
        "actual_revision": 2,
    }
    stale_defer = review(client, tokens, mission, "defer", expected=1)
    assert stale_defer.status_code == 409 and stale_defer.json()["reason"] == "stale_revision"
    current = client.get(
        f"/api/v1/missions/{mission['mission_id']}", headers=auth(tokens, "operator")
    )
    assert current.json()["current_revision"] == 2
    assert current.json()["revisions"][1]["envelope"]["objective"] == "first"


def test_deferred_can_reopen_and_rejected_is_final(client, tokens):
    mission = propose(client, tokens)
    deferred = review(client, tokens, mission, "defer", note="weather").json()
    assert deferred["status"] == "deferred"
    blocked = review(client, tokens, deferred, "modify", mission=spec())
    assert blocked.status_code == 409 and blocked.json()["reason"] == "invalid_transition"
    reopened = review(client, tokens, deferred, "reopen").json()
    assert reopened["status"] == "pending_review"
    rejected = review(client, tokens, reopened, "reject", note="out of scope").json()
    assert rejected["status"] == "rejected"
    for action in ("reopen", "defer", "reject"):
        response = review(client, tokens, rejected, action)
        assert response.status_code == 409 and response.json()["reason"] == "invalid_transition"
    assert [d["action"] for d in rejected["decisions"]] == ["defer", "reopen", "reject"]


def test_rejected_and_deferred_missions_create_no_flight_command(client, tokens):
    deferred = review(client, tokens, propose(client, tokens), "defer").json()
    rejected = review(client, tokens, propose(client, tokens), "reject").json()
    assert {deferred["status"], rejected["status"]} == {"deferred", "rejected"}
    for mission in (deferred, rejected):
        assert mission["approval"] is None and mission["executions"] == []
        response = client.post(
            f"/api/v1/missions/{mission['mission_id']}/dispatch",
            json={"expected_revision": 1},
            headers=auth(tokens, "operator"),
        )
        assert response.status_code == 409 and response.json()["reason"] == "invalid_transition"
    with client.app.state.database.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM executions").scalar() == 0


@pytest.mark.parametrize(
    ("path", "kind", "body"),
    [
        ("/api/v1/missions/manual", "agent", spec()),
        ("/api/v1/missions/manual", "executor", spec()),
        ("/api/v1/missions/proposals", "operator", proposal()),
        ("/api/v1/missions/proposals", "executor", proposal()),
    ],
)
def test_each_entry_point_needs_its_own_principal(client, tokens, path, kind, body):
    response = client.post(path, json=body, headers=auth(tokens, kind))
    assert response.status_code == 403 and response.json()["reason"] == "missing_scope"


@pytest.mark.parametrize("kind", ["agent", "executor"])
def test_only_the_operator_reviews(client, tokens, kind):
    mission = propose(client, tokens)
    response = review(client, tokens, mission, "reject", kind=kind)
    assert response.status_code == 403
    assert (
        client.get(
            f"/api/v1/missions/{mission['mission_id']}", headers=auth(tokens, "operator")
        ).json()["status"]
        == "pending_review"
    )


def test_mission_actions_need_an_active_run(settings, tokens):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/missions/proposals", json=proposal(), headers=auth(tokens, "agent")
        )
        assert response.status_code == 409 and response.json()["reason"] == "no_active_run"
        run = client.post("/api/v1/runs", json={}, headers=auth(tokens, "operator")).json()
        seed_report(client.app)
        mission = propose(client, tokens)
        client.post(f"/api/v1/runs/{run['run_id']}/end", headers=auth(tokens, "operator"))
        response = review(client, tokens, mission, "defer")
        assert response.status_code == 409 and response.json()["reason"] == "no_active_run"


def test_history_and_provenance_survive_restart_and_reach_the_run_export(settings, tokens):
    with TestClient(create_app(settings)) as client:
        run = client.post("/api/v1/runs", json={}, headers=auth(tokens, "operator")).json()
        seed_report(client.app)
        body = proposal()
        mission = propose(client, tokens, body)
        mission = review(
            client, tokens, mission, "modify", mission=spec(objective="revised")
        ).json()
        mission = review(client, tokens, mission, "defer").json()
        mission = review(client, tokens, mission, "reopen").json()
        review(client, tokens, mission, "reject")

    with TestClient(create_app(settings)) as client:
        view = client.get(
            f"/api/v1/missions/{mission['mission_id']}", headers=auth(tokens, "operator")
        ).json()
        exported = client.get(
            f"/api/v1/runs/{run['run_id']}/export", headers=auth(tokens, "operator")
        ).json()
    assert view["status"] == "rejected" and view["current_revision"] == 2
    assert [r["envelope"]["objective"] for r in view["revisions"]] == [body["objective"], "revised"]
    assert view["source_report_ids"] == body["source_report_ids"]
    assert [d["action"] for d in view["decisions"]] == ["modify", "defer", "reopen", "reject"]
    assert [e["event_type"] for e in exported["events"]] == [
        "RunStarted",
        "MissionProposed",
        "MissionRevised",
        "MissionDeferred",
        "MissionReopened",
        "MissionRejected",
    ]
    correlation = exported["missions"][mission["mission_id"]]
    assert correlation["proposal_ids"] == [body["proposal_id"]]
    assert correlation["revisions"] == [1, 2]
    assert exported["manifest"]["zone_catalog"].startswith("sha256:")


def test_unknown_mission_is_not_found(client, tokens):
    response = client.get(f"/api/v1/missions/{uuid4()}", headers=auth(tokens, "operator"))
    assert response.status_code == 404 and response.json()["reason"] == "not_found"


def test_invalid_zone_catalog_stops_startup(settings, tmp_path):
    zones = tmp_path / "zones"
    zones.mkdir()
    (zones / "demo-zone-a.json").write_text('{"schema_version": 1, "zone": {}}')
    with pytest.raises(ValueError), TestClient(create_app(replace(settings, zones_dir=zones))):
        pass


def test_proposed_at_is_kept_in_the_idempotency_hash(client, tokens):
    body = proposal()
    propose(client, tokens, body)
    later = {**body, "proposed_at": datetime(2026, 11, 4, 9, 0, tzinfo=UTC).isoformat()}
    response = client.post("/api/v1/missions/proposals", json=later, headers=auth(tokens, "agent"))
    assert response.status_code == 409 and response.json()["reason"] == "duplicate"


def run_concurrently(first, second, started):
    """Run ``first``; start ``second`` once ``first`` signals ``started``."""

    results = {}
    one = threading.Thread(target=lambda: results.__setitem__("first", first()))
    one.start()
    assert started.wait(10)
    two = threading.Thread(target=lambda: results.__setitem__("second", second()))
    two.start()
    one.join(30)
    two.join(30)
    return results["first"], results["second"]


def test_concurrent_identical_proposals_return_one_mission(client, tokens, monkeypatch):
    """An agent retry racing its in-flight original gets the same mission, not a 500."""

    body = proposal()
    started = threading.Event()
    real_build = proposals.build_envelope

    def slow_first(spec, zones):
        if not started.is_set():
            started.set()
            time.sleep(0.5)  # the retry arrives while this submission is still in flight
        return real_build(spec, zones)

    monkeypatch.setattr(proposals, "build_envelope", slow_first)

    def submit():
        return client.post("/api/v1/missions/proposals", json=body, headers=auth(tokens, "agent"))

    first, second = run_concurrently(submit, submit, started)
    assert (first.status_code, second.status_code) == (201, 200), second.text
    assert first.json()["mission_id"] == second.json()["mission_id"]
    listed = client.get("/api/v1/missions", headers=auth(tokens, "operator")).json()
    assert len(listed) == 1


def test_review_losing_a_race_reports_the_actual_revision(client, tokens, monkeypatch):
    mission = propose(client, tokens)
    barrier = threading.Barrier(2, timeout=10)
    real_existing = review_module.existing_mission

    def both_read_revision_one(session, mission_id):
        loaded = real_existing(session, mission_id)
        barrier.wait()
        return loaded

    monkeypatch.setattr(review_module, "existing_mission", both_read_revision_one)
    results = []

    def act(action):
        results.append(review(client, tokens, mission, action, expected=1))

    threads = [threading.Thread(target=act, args=(action,)) for action in ("defer", "reject")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    loser = next(r for r in results if r.status_code == 409)
    assert sorted(r.status_code for r in results) == [200, 409]
    assert loser.json()["reason"] == "stale_revision"
    assert loser.json()["actual_revision"] == 1  # defer/reject keep the revision number
