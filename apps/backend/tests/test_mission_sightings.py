"""UI-SGT01 (#165): a mission's sightings are those its drone captured between dispatch and
landing, from the execution events; the run's list keeps every sighting.

Controlled checks: HTTP calls stand in for the executor (as in ``test_dispatch``) and the
sightings come from the controlled flight of ``test_spatial_memory`` (uav-1, captures at
10, 11, 12, 12, 13, 14, 15 and 16 s of simulation time).
"""

# The fixtures are imported from test_dispatch, so their parameters redefine those names.
# ruff: noqa: F811

from uuid import UUID, uuid4

from argus_backend.features.missions.flight_windows import FlightWindow, run_flight_windows
from argus_backend.features.spatial_memory.ingest import ingest
from test_dispatch import (  # noqa: F401 (fixtures)
    claim,
    client,
    clock,
    dispatched,
    get,
    post,
    telemetry,
    tokens,
)
from test_spatial_memory import S, flight, inputs

MS = 1_000_000


def report(client, tokens, execution_id, state, at_ns):
    body = {
        "metadata": {
            "schema_version": 1,
            "event_id": str(uuid4()),
            "run_id": client.run["run_id"],
            "producer_id": "uav-1",
            "sequence": 1,
            "simulation_time_ns": at_ns,
            "recorded_at": "2026-11-04T08:00:00Z",
        },
        "execution_id": str(execution_id),
        "uav_id": "uav-1",
        "state": state,
    }
    response = post(client, tokens, "uav-1", f"/api/v1/executions/{execution_id}/events", body)
    assert response.status_code == 200, response.text


def fly(client, tokens, dispatched_ns, landed_ns=None):
    """Dispatch a mission on uav-1; the executor reports receipt, start and (if given) landing."""

    mission, execution = dispatched(client, tokens)
    claim(client, tokens)
    report(client, tokens, execution["execution_id"], "received", dispatched_ns)
    report(client, tokens, execution["execution_id"], "started", dispatched_ns + 100 * MS)
    if landed_ns is not None:
        report(client, tokens, execution["execution_id"], "completed", landed_ns)
    return mission


def record_sightings(client, tmp_path):
    database = client.app.state.database
    data_dir = client.app.state.settings.data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    ingest(database, data_dir, inputs(flight(tmp_path)))


def seconds(client, tokens, query):
    """Capture times (whole seconds) of the listed sightings, oldest first."""

    return sorted(
        s["capture_time_ns"] // S for s in get(client, tokens, f"/api/v1/sightings{query}")
    )


def test_each_mission_lists_only_what_its_drone_saw_between_dispatch_and_landing(
    client, tokens, tmp_path
):
    first = fly(client, tokens, 9 * S + 500 * MS, 12 * S + 500 * MS)
    second = fly(client, tokens, 13 * S + 500 * MS, 15 * S + 500 * MS)
    record_sightings(client, tmp_path)

    assert seconds(client, tokens, f"?mission_id={first['mission_id']}") == [10, 11, 12, 12]
    assert seconds(client, tokens, f"?mission_id={second['mission_id']}") == [14, 15]
    # 13 s (between the flights) and 16 s (after both) belong to no mission, yet the run's
    # list, and so the home page's count, keeps them.
    assert seconds(client, tokens, "") == [10, 11, 12, 12, 13, 14, 15, 16]
    run = client.run["run_id"]
    assert len(seconds(client, tokens, f"?run_id={run}")) == 8
    # The cards carry the same view as the run's list.
    card = get(client, tokens, f"/api/v1/sightings?mission_id={second['mission_id']}")[0]
    whole = {s["observation_id"]: s for s in get(client, tokens, "/api/v1/sightings")}
    assert card == whole[card["observation_id"]]

    # In flight (no landing yet) the list grows with what arrives: the window is still open.
    third = fly(client, tokens, 15 * S + 800 * MS)
    assert seconds(client, tokens, f"?mission_id={third['mission_id']}") == [16]
    assert seconds(client, tokens, f"?mission_id={first['mission_id']}") == [10, 11, 12, 12]


def test_a_mission_never_flown_has_none_and_other_runs_or_missions_are_refused(
    client, tokens, tmp_path
):
    record_sightings(client, tmp_path)
    mission, _ = dispatched(client, tokens)  # never acknowledged by an executor
    assert seconds(client, tokens, f"?mission_id={mission['mission_id']}") == []
    other_run = f"&run_id={uuid4()}"
    assert seconds(client, tokens, f"?mission_id={mission['mission_id']}{other_run}") == []
    unknown = client.get(
        f"/api/v1/sightings?mission_id={uuid4()}",
        headers={"Authorization": f"Bearer {tokens['operator']}"},
    )
    assert unknown.status_code == 404 and unknown.json()["reason"] == "not_found"
    agent = client.get(
        f"/api/v1/sightings?mission_id={mission['mission_id']}",
        headers={"Authorization": f"Bearer {tokens['agent']}"},
    )
    assert agent.status_code == 403


def test_a_flight_closed_without_a_landing_report_ends_where_the_next_one_starts(
    client, tokens, clock, tmp_path
):
    lost = fly(client, tokens, 9 * S + 500 * MS)
    clock.advance(6)  # telemetry stale in flight → uncertain
    execution_id = get(client, tokens, f"/api/v1/missions/{lost['mission_id']}")["executions"][0][
        "execution_id"
    ]
    telemetry(client, tokens)
    resolved = post(
        client,
        tokens,
        "operator",
        f"/api/v1/executions/{execution_id}/resolve",
        {"state": "failed", "note": "landed by PX4; the executor's report was lost"},
    )
    assert resolved.status_code == 200, resolved.text
    later = fly(client, tokens, 13 * S + 500 * MS, 15 * S + 500 * MS)
    record_sightings(client, tmp_path)

    assert seconds(client, tokens, f"?mission_id={lost['mission_id']}") == [10, 11, 12, 12, 13]
    assert seconds(client, tokens, f"?mission_id={later['mission_id']}") == [14, 15]
    with client.app.state.database.unit_of_work() as session:
        windows = run_flight_windows(session, UUID(client.run["run_id"]))
    assert [(w.start_ns, w.end_ns) for w in windows] == [
        (9 * S + 500 * MS, 13 * S + 500 * MS - 1),
        (13 * S + 500 * MS, 15 * S + 500 * MS),
    ]


def test_a_window_matches_its_uav_and_includes_dispatch_and_landing():
    window = FlightWindow(uuid4(), uuid4(), "uav-1", 10 * S, 20 * S)
    assert window.contains("uav-1", 10 * S) and window.contains("uav-1", 20 * S)
    assert not window.contains("uav-1", 10 * S - 1) and not window.contains("uav-1", 20 * S + 1)
    assert not window.contains("uav-2", 15 * S)
    flying = FlightWindow(uuid4(), uuid4(), "uav-2", 10 * S, None)
    assert flying.contains("uav-2", 10**15) and not flying.contains("uav-1", 15 * S)
