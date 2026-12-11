"""UI-SLM01 (#167): one UAV's SLAM over a mission's flight window, for the mission page.

Controlled SLAM records go through the real executor journal and live synchronization (#95),
as in ``test_observation_sync``: initializing, tracking, a pure rebase, a degraded stretch,
a loss and a reset into a new, unaligned map session.
"""

import builtins
import json
import math
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from argus_backend.features.missions.flight_windows import FlightWindow as MissionWindow
from argus_backend.features.runs.models import RunEvent
from argus_backend.features.spatial_memory import api as api_module
from argus_backend.features.spatial_memory import slam_view as view_module
from argus_backend.features.spatial_memory.models import SyncEntry
from argus_backend.features.spatial_memory.slam_view import TimeWindow, slam_view
from argus_executor.observations import Sources
from memory_support import (
    CALIBRATION,
    DOWN,
    MAP,
    NEW_SESSION,
    SESSION,
    AnnotationRun,
    StageRuns,
    aligned,
)
from sqlalchemy import func, select
from test_observation_sync import Vehicle, database, get, ground  # noqa: F401 (fixture)

S = 1_000_000_000
B1 = "uav_1/est_a/map_s0_b1"
ALIGNMENT = aligned(math.pi / 2, (1.0, 2.0, 0.0), 9 * S) | {"alignment_version": 1}
"""Mission = R(90°) · map + (1, 2, 0): a map point (x, y, z) is at (1 - y, 2 + x, z)."""


def mission(x: float, y: float, z: float) -> dict:
    return {"east_m": 1.0 - y, "north_m": 2.0 + x, "up_m": z}


class SlamFlight:
    """| t (s) | estimator                                   | sighting               |
    | 6     | initializing (session A)                    |                        |
    | 7     | pose while initializing: never drawn        |                        |
    | 8     | tracking                                    |                        |
    | 9-11  | poses (b0) along map x                      | 10: placed             |
    | 11.5  | pure rebase b0 → b1 (+1 m map x)            |                        |
    | 12    | pose (b1): (6, 0) in b0                     | 12: depth_unavailable  |
    | 13.5  | degraded                                    |                        |
    | 14    | pose (degraded): drawn                      |                        |
    | 15    | lost                                        |                        |
    | 17    |                                             | 17: tracking_lost      |
    | 20    | reset into session B (no alignment)         |                        |
    | 21    | tracking (session B)                        |                        |
    | 22-23 | poses in session B: a break, never drawn    | 22, 23: session_reset  |
    """

    def __init__(self, root: Path) -> None:
        runs = self.runs = StageRuns(root / "stages")
        runs.references([(t * S, 0.0 if t <= 5 or t >= 31 else 5.0) for t in range(1, 36)])
        runs.event(6 * S, "status", "initializing")
        runs.pose(7 * S, 7, (0.0, 0.0, 10.0), DOWN, tracking="initializing")
        runs.event(8 * S, "status", "tracking")
        for t in (9, 10, 11):
            runs.pose(t * S, t, (2.0 * (t - 9), 0.0, 10.0), DOWN)
        runs.event(
            11 * S + S // 2,
            "rebase",
            "tracking",
            rebase={
                "parent_frame": MAP,
                "child_frame": B1,
                "translation_m": {"x": 1.0, "y": 0.0, "z": 0.0},
                "rotation_xyzw": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
            },
        )
        runs.pose(12 * S, 12, (5.0, 0.0, 10.0), DOWN, frame=B1)
        runs.event(13 * S + S // 2, "status", "degraded")
        runs.pose(14 * S, 14, (8.0, 0.0, 10.0), DOWN, frame=B1, tracking="degraded")
        runs.event(15 * S, "status", "lost")
        runs.event(20 * S, "reset", "initializing", session=NEW_SESSION, previous=SESSION)
        runs.event(21 * S, "status", "tracking", session=NEW_SESSION)
        for t in (22, 23):
            runs.pose(
                t * S, t, (0.0, 1.0, 10.0), DOWN, session=NEW_SESSION, frame="uav_1/est_a/map_s1_b0"
            )
        runs.event(30 * S, "status", "tracking", session=NEW_SESSION)
        centre = {"box": (300.0, 220.0, 40.0, 40.0), "confidence": 0.8}
        for t in (10, 17, 22, 23):
            runs.capture(t * S, [centre | {"depth": ("resolved", 320, 240, 8.0)}])
        runs.capture(12 * S, [centre | {"depth": ("unresolved", "no_valid_disparity")}])
        runs.write(ALIGNMENT)
        (runs.slam / "alignments.jsonl").write_text(json.dumps(ALIGNMENT) + "\n")
        self.vlm = AnnotationRun(root / "vlm", runs)
        self.depth = root / "depth-later"
        self.sources = Sources(
            detector=runs.det,
            depth=self.depth,
            slam=runs.slam,
            annotations=self.vlm.folder,
            calibration=CALIBRATION,
        )

    def land(self) -> None:
        shutil.copytree(self.runs.dpt, self.depth)
        (self.depth / "regions-summary.json").write_text("{}")
        (self.runs.slam / "run-end.json").write_text("{}")
        (self.runs.det / "summary.json").write_text("{}")
        (self.vlm.folder / "summary.json").write_text("{}")


@pytest.fixture
def flown(tmp_path, ground):  # noqa: F811
    flight = SlamFlight(tmp_path)
    vehicle = Vehicle(flight, ground, tmp_path / "vehicle" / "journal.sqlite")
    vehicle.step()
    return flight, vehicle, ground


def view(ground, window: TimeWindow, *, after_s: float = 1.0) -> dict:  # noqa: F811
    with database(ground).unit_of_work() as session:
        last = session.scalar(
            select(func.max(SyncEntry.received_at)).where(SyncEntry.kind == "slam_record")
        )
        return slam_view(session, ground.run_id, "uav-1", window, last + timedelta(seconds=after_s))


def test_state_session_and_reset_warnings_follow_the_estimators_records(flown):
    flight, vehicle, link = flown
    flight.land()
    for _ in range(3):
        vehicle.step()
    # The window ends while the estimator is degraded: that is the state shown.
    during = view(link, TimeWindow(8 * S, 14 * S))
    assert during["tracking"] == "degraded" and during["tracking_since_ns"] == 13 * S + S // 2
    assert during["session"]["map_session_id"] == SESSION and during["session"]["aligned"]
    assert during["resets"] == []
    after = view(link, TimeWindow(8 * S, 31 * S, ended=True))
    assert after["tracking"] == "tracking" and after["tracking_since_ns"] == 21 * S
    assert after["estimator"] == {
        "estimator_instance_id": "est-a",
        "pipeline": "controlled estimator",
    }
    assert [(s["map_session_id"], s["started_by"], s["aligned"]) for s in after["sessions"]] == [
        (SESSION, "start", True),
        (NEW_SESSION, "reset", False),
    ]
    assert after["session"]["index"] == 2
    assert after["alignment"] == {
        "status": "aligned",
        "version": 1,
        "map_session_id": SESSION,
        "detail": None,
    }
    [reset] = after["resets"]
    assert reset["time_ns"] == 20 * S and reset["previous_session_id"] == SESSION
    assert reset["map_session_id"] == NEW_SESSION and reset["received_at"] is not None
    assert reset["unplaced_sightings"] == 2  # 22 and 23 s; 17 s was lost before the reset


def test_freshness_shows_live_stale_ended_and_no_data(flown):
    _, _, link = flown
    flying = TimeWindow(8 * S)
    assert view(link, flying)["freshness"] == "live"
    stale = view(link, flying, after_s=30)
    assert stale["freshness"] == "stale" and stale["age_s"] == pytest.approx(30.0)
    assert view(link, TimeWindow(8 * S, 31 * S, ended=True), after_s=30)["freshness"] == "ended"
    # A flight after the estimator's last record: nothing of it is shown as current.
    later = view(link, TimeWindow(100 * S))
    assert later["freshness"] == "no_data" and later["tracking"] is None
    assert later["path"]["segments"] == [] and later["resets"] == []


def test_no_slam_data_at_all(ground):  # noqa: F811
    with database(ground).unit_of_work() as session:
        result = slam_view(session, ground.run_id, "uav-1", TimeWindow(0), datetime.now(UTC))
    assert result["freshness"] == "no_data" and result["updated_at"] is None
    assert result["alignment"]["status"] == "none"
    assert result["placement"] == {"sightings": 0, "placed": 0, "unplaced": 0, "reasons": {}}


def test_the_path_is_aligned_mission_positions_with_breaks(flown):
    flight, vehicle, link = flown
    flight.land()
    vehicle.step()
    path = view(link, TimeWindow(None, 31 * S, ended=True))["path"]
    assert path["poses"] == 8 and path["drawn_poses"] == 5
    [segment] = path["segments"]
    expected = [(9, (0, 0, 10)), (10, (2, 0, 10)), (11, (4, 0, 10)), (12, (6, 0, 10))]
    expected.append((14, (9, 0, 10)))  # the degraded pose is SLAM's estimate: drawn
    assert [p["t_ns"] for p in segment] == [t * S for t, _ in expected]
    for point, (_, xyz) in zip(segment, expected, strict=True):
        assert {k: point[k] for k in ("east_m", "north_m", "up_m")} == pytest.approx(mission(*xyz))
    first, last = path["breaks"]
    assert (first["reason"], first["from_ns"], first["to_ns"]) == ("initializing", None, 9 * S)
    # The new session after the reset is never drawn in the old session's place.
    assert last["reason"] == "unaligned_session" and last["map_session_id"] == NEW_SESSION
    assert (last["from_ns"], last["to_ns"], last["poses"]) == (14 * S, None, 2)


def test_a_gap_in_poses_breaks_the_line_and_the_path_is_downsampled(flown, monkeypatch):
    _, _, link = flown
    monkeypatch.setattr(view_module, "GAP_NS", int(1.5 * S))
    path = view(link, TimeWindow(8 * S))["path"]
    assert [len(s) for s in path["segments"]] == [4, 1]
    assert path["breaks"][0]["reason"] == "no_poses"
    assert (path["breaks"][0]["from_ns"], path["breaks"][0]["to_ns"]) == (12 * S, 14 * S)
    monkeypatch.setattr(view_module, "GAP_NS", 3 * S)
    monkeypatch.setattr(view_module, "MAX_PATH_POINTS", 3)
    path = view(link, TimeWindow(8 * S))["path"]
    [segment] = path["segments"]
    assert path["downsampled"] and len(segment) <= 3
    assert (segment[0]["t_ns"], segment[-1]["t_ns"]) == (9 * S, 14 * S)


def test_placement_counts_match_the_sightings_api(flown):
    flight, vehicle, link = flown
    flight.land()
    for _ in range(3):
        vehicle.step()
    window = TimeWindow(8 * S, 31 * S, ended=True)
    placement = view(link, window)["placement"]
    listed = [
        s
        for s in get(link, f"/sightings?run_id={link.run_id}")
        if s["uav_id"] == "uav-1" and 8 * S <= s["capture_time_ns"] <= 31 * S
    ]
    reasons: dict[str, int] = {}
    for s in listed:
        if s["estimate_status"] != "resolved":
            reasons[s["unresolved_reason"]] = reasons.get(s["unresolved_reason"], 0) + 1
    assert placement["sightings"] == len(listed) == 5
    assert placement["placed"] == sum(s["estimate_status"] == "resolved" for s in listed) == 1
    assert (
        placement["reasons"]
        == reasons
        == {
            "session_reset": 2,
            "depth_unavailable": 1,
            "tracking_lost": 1,
        }
    )
    # The window bounds the sightings like the SLAM records.
    assert view(link, TimeWindow(15 * S, 21 * S, ended=True))["placement"]["sightings"] == 1


def test_the_view_reads_no_file_and_changes_nothing(flown, monkeypatch):
    flight, vehicle, link = flown
    flight.land()
    vehicle.step()
    with database(link).unit_of_work() as session:
        events = session.scalar(select(func.count()).select_from(RunEvent))
        states = dict(session.execute(select(SyncEntry.sequence, SyncEntry.state)).all())

    def refuse(*args, **kwargs):
        raise AssertionError("the SLAM view opened a file")

    view_module._READERS.clear()
    monkeypatch.setattr(builtins, "open", refuse)
    for name in ("open", "read_text", "read_bytes"):
        monkeypatch.setattr(Path, name, refuse)
    with database(link).unit_of_work() as session:
        result = slam_view(session, link.run_id, "uav-1", TimeWindow(8 * S), datetime.now(UTC))
        assert not (session.new or session.dirty or session.deleted)
    monkeypatch.undo()
    assert result["path"]["drawn_poses"] == 5
    with database(link).unit_of_work() as session:
        assert session.scalar(select(func.count()).select_from(RunEvent)) == events
        assert dict(session.execute(select(SyncEntry.sequence, SyncEntry.state)).all()) == states


def test_the_slam_view_names_no_truth_or_simulator_source_and_no_decision():
    source = Path(view_module.__file__).read_text()
    for word in ("truth", "evaluation", "answer_key", "gazebo", "/model/", "/world/"):
        assert word not in source.lower(), word
    for word in ("dispatch(", "approve(", "record_event", "session.add", "_mark("):
        assert word not in source, word


def test_the_mission_route_shows_each_flight_newest_first(flown, monkeypatch):
    flight, vehicle, link = flown
    flight.land()
    vehicle.step()
    mission_id, first, second = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    windows = [
        MissionWindow(first, mission_id, "uav-1", 8 * S, 14 * S),
        MissionWindow(second, mission_id, "uav-1", 18 * S, None),
    ]
    monkeypatch.setattr(api_module, "mission_flight_windows", lambda _s, _m: (link.run_id, windows))
    flights = get(link, f"/missions/{mission_id}/slam")
    assert [f["execution_id"] for f in flights] == [str(second), str(first)]
    flying, landed = flights
    assert flying["window"] == {"start_ns": 18 * S, "end_ns": None, "ended": False}
    assert flying["tracking"] == "tracking" and len(flying["resets"]) == 1
    assert flying["path"]["segments"] == [] and flying["path"]["breaks"][0]["poses"] == 2
    assert landed["freshness"] == "ended" and landed["tracking"] == "degraded"
    assert landed["path"]["drawn_poses"] == 5


def test_an_unknown_mission_is_not_found(ground):  # noqa: F811
    reply = ground.client.get(
        f"/api/v1/missions/{uuid.uuid4()}/slam",
        headers={"Authorization": f"Bearer {ground.tokens['operator']}"},
    )
    assert reply.status_code == 404
