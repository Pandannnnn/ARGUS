"""Launch configuration and runtime matching before a configured run (M2-CFG02, #97).

Controlled checks: temporary databases, the report monitor set on the app, and telemetry
and runtime reports posted as an executor would post them. The SLAM catalog is the shipped
one (admitted by #91). Nothing here launches a process, and no check here shows that a real
runtime matches; that evidence is recorded separately (docs/evidence/m2-cfg02.md).
"""

import hashlib
import json
import re
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from argus_backend.app import create_app
from argus_backend.features.fleet.registry import add_uav
from argus_backend.features.runs import launch as launch_module
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.settings import Settings
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient
from launch_support import (
    auth,
    launch,
    post_runtime,
    prepare,
    runtime_report,
    slam_identity,
    start,
    telemetry,
    use_monitor,
    verify,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONFIG_ID = "orbslam3-stereo-inertial-v1"
SHIPPED = json.loads((REPOSITORY_ROOT / f"config/slam/{CONFIG_ID}.json").read_text())
T0 = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


def sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def catalogs(tmp_path):
    zones = tmp_path / "zones"
    zones.mkdir()
    zone = json.loads((REPOSITORY_ROOT / "config/zones/demo-zone-a.json").read_text())
    zone["uav_ids"] = ["uav-1", "uav-2"]
    (zones / "demo-zone-a.json").write_text(json.dumps(zone))
    return {"zones": zones}


@pytest.fixture
def tokens(principals_file):
    store = PrincipalStore(principals_file)
    issued = {}
    for name, kind, uav in (
        ("operator", PrincipalKind.OPERATOR, None),
        ("agent", PrincipalKind.AGENT, None),
        ("uav-1", PrincipalKind.EXECUTOR, "uav-1"),
        ("uav-2", PrincipalKind.EXECUTOR, "uav-2"),
    ):
        issued[name] = store.add(kind, uav_id=uav)[1]
    return issued


@pytest.fixture
def client(settings: Settings, catalogs, tmp_path):
    app = create_app(
        Settings(
            database_url=settings.database_url,
            principals_file=settings.principals_file,
            data_dir=settings.data_dir,
            zones_dir=catalogs["zones"],
        )
    )
    with TestClient(app) as client:
        client.clock = Clock()
        app.state.clock = client.clock
        with app.state.database.unit_of_work() as session:
            for uav in ("uav-1", "uav-2"):
                add_uav(session, uav, model="gz_x500", namespace=uav.replace("-", "_"))
        client.tmp_dir = tmp_path
        yield client


def settings_body(**overrides):
    return {
        "mode": "interactive",
        "uav_ids": ["uav-1"],
        "scenario": {"scene_id": "flood-dev-a", "variant": "baseline"},
        "reports": {"monitor_id": "demo"},
        "slam": {"configuration_id": CONFIG_ID},
        **overrides,
    }


def profile(client, tokens, name="Dev A", **overrides):
    response = client.post(
        "/api/v1/run-profiles",
        json={"name": name, "settings": settings_body(**overrides)},
        headers=auth(tokens),
    )
    assert response.status_code == 201, response.text
    return response.json()


def prepared(client, tokens, **overrides):
    response = prepare(client, tokens, profile(client, tokens, **overrides))
    assert response.status_code == 200, response.text
    return response.json()


def events(client, tokens, run_id, kind=None):
    export = client.get(f"/api/v1/runs/{run_id}/export", headers=auth(tokens)).json()
    return [e for e in export["events"] if kind is None or e["event_type"] == kind]


def refused(response, reason, *fragments):
    assert response.status_code in (409, 422), response.text
    body = response.json()
    assert body["reason"] == reason, body
    for fragment in fragments:
        assert fragment in body["detail"], body["detail"]


# --- prepare -----------------------------------------------------------------------------------


def test_prepare_resolves_and_instructs_but_starts_nothing(client, tokens, monkeypatch):
    def no_process(*args, **kwargs):
        raise AssertionError("preparing a launch started a process")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    first = prepared(client, tokens)
    again = prepare(client, tokens, {"profile_id": first["profile_id"]}).json()
    assert again["launch_sha256"] == first["launch_sha256"]  # stable: identifies the config

    expected = first["expected_runtime"]
    assert expected["uavs"] == {
        "uav-1": {
            "px4_namespace": "/uav_1",
            "init_reference_topic": "/uav_1/fmu/out/vehicle_local_position_v1",
        }
    }
    assert expected["world_name"] == "flood_dev_a_baseline"
    assert expected["vehicle"] == "x500_stereo"
    assert expected["slam"] == {
        "pipeline": "orb-slam3 stereo-inertial",
        "native_tree": SHIPPED["runtime"]["native_tree"],
        "pins_sha256": sha256(REPOSITORY_ROOT / "experiments/slam/orbslam3/pins.json"),
        "settings_sha256": SHIPPED["runtime"]["settings_sha256"],
        "calibration_sha256": sha256(
            REPOSITORY_ROOT / "simulation/models/x500_stereo/calibration.json"
        ),
        "historical_corrections": "native",
    }
    steps = {step["component"]: step for step in first["instructions"]}
    assert set(steps) == {
        "scenario",
        "report_monitor",
        "uav-1.px4_executor",
        "uav-1.slam",
        "verification",
    }
    command = steps["uav-1.px4_executor"]["command"]
    for part in (
        "ARGUS_VEHICLE=x500_stereo",
        "ARGUS_GZ_WORLDS_DIR=data/scenes/flood-dev-a/baseline",
        "PX4_GZ_WORLD=flood_dev_a_baseline",
        "sitl_executor.sh external",
    ):
        assert part in command
    assert "<uav-1 executor token>" in command  # never a real credential
    assert "run_adapter.sh live" in steps["uav-1.slam"]["command"]
    assert steps["report_monitor"]["config"]["sources"] == [
        "synthetic-barangay",
        "synthetic-ndrrmc",
    ]

    # Preparing records nothing and starts no run.
    assert client.get("/api/v1/runs", headers=auth(tokens)).json() == []


def test_the_shipped_catalog_runtime_matches_its_pinned_files():
    """The expectations are what the pinned files produce, not a separate claim."""

    import sys

    sys.path.insert(0, str(REPOSITORY_ROOT / "experiments/slam/orbslam3"))
    from argus_orb01 import settings as generator
    from argus_slam.orbslam3.normalizer import PIPELINE

    assert SHIPPED["admission"]["status"] == "admitted"  # #91; the tests use this very entry
    files = {pinned["role"]: REPOSITORY_ROOT / pinned["path"] for pinned in SHIPPED["files"]}
    runtime = SHIPPED["runtime"]
    pins = json.loads(files["pins"].read_text())["orbslam3"]
    calibration = json.loads(files["calibration"].read_text())
    _, meta = generator.render(files["calibration"])
    assert runtime["native_tree"] == pins["patched_tree"] == SHIPPED["upstream"]["patched_tree"]
    assert runtime["settings_sha256"] == meta["settings_sha256"]
    assert calibration["rig_sha256"] == sha256(files["rig"])
    assert runtime["declared_pipeline"] == PIPELINE
    assert files["calibration"].parent.name == runtime["vehicle"]
    script = (REPOSITORY_ROOT / "experiments/slam/orbslam3/scripts/run_adapter.sh").read_text()
    assert f"INIT_TOPIC=/uav_1/{runtime['init_reference']}" in script


def test_the_adapter_identity_from_the_real_files_matches(client, tokens, tmp_path):
    """The adapter's own identity code on the real pinned files (settings rendered by the
    pinned generator, as run_adapter.sh does) verifies; one changed tuning value does not."""

    import sys

    sys.path.insert(0, str(REPOSITORY_ROOT / "experiments/slam/orbslam3"))
    from argus_orb01 import settings as generator
    from argus_slam.orbslam3 import node

    ready = prepared(client, tokens)
    expected = ready["expected_runtime"]
    calibration = REPOSITORY_ROOT / "simulation/models/x500_stereo/calibration.json"

    def identity(overrides=None):
        text, meta = generator.render(calibration, overrides)
        settings = tmp_path / f"settings-{len(overrides or {})}.yaml"
        settings.write_text(text)
        p = {
            "uav_id": "uav-1",
            "estimator_instance_id": "orbslam3-a",
            "upstream_ref": "UZ-SLAMLab/ORB_SLAM3@4452a3c4ab75+5 ARGUS patches",
            "config_sha256": meta["settings_sha256"],
            "wrapper_sha256": "sha256:" + "1" * 64,
            "calibration": str(calibration),
            "init_reference_topic": "/uav_1/fmu/out/vehicle_local_position_v1",
            "settings": str(settings),
            "pins": str(REPOSITORY_ROOT / "experiments/slam/orbslam3/pins.json"),
            "native_tree": SHIPPED["runtime"]["native_tree"],
        }
        return node.runtime_identity(p, instance_id="adapter-1") | node.liveness(9, 1.0, 1.5)

    use_monitor(client, tmp_path, ready)
    telemetry(client, tokens, "uav-1")
    body = runtime_report(client, expected, "uav-1")
    body["slam"] = identity() | {"received_age_s": 0.4}
    post_runtime(client, tokens, "uav-1", body)
    assert verify(client, tokens, ready)["verified"] is True

    body = runtime_report(client, expected, "uav-1")
    body["slam"] = identity({"ORBextractor.nFeatures": "1500"}) | {"received_age_s": 0.4}
    post_runtime(client, tokens, "uav-1", body)
    problems = verify(client, tokens, ready)["problems"]
    assert [(p["component"], p["code"]) for p in problems] == [("uav-1.slam", "mismatch")]
    assert "settings_sha256" in problems[0]["detail"]


# --- the flow: prepare, launch, verify, start --------------------------------------------------


def test_prepare_launch_verify_start(client, tokens):
    ready = prepared(client, tokens)
    before = verify(client, tokens, ready)
    assert before["verified"] is False
    assert {(p["component"], p["code"]) for p in before["problems"]} == {
        ("report_monitor", "unavailable"),
        ("uav-1.fleet", "missing"),
        ("uav-1.runtime", "missing"),
    }
    refused(start(client, tokens, ready), "not_ready", "uav-1.runtime: missing")

    launch(client, tokens, client.tmp_dir, ready)
    checked = verify(client, tokens, ready)
    assert checked["verified"] is True, checked["problems"]
    observed = checked["observed"]["uavs"]["uav-1"]
    assert observed["fleet"]["availability"] == "available"
    assert observed["runtime"]["report"]["world"]["names"] == ["flood_dev_a_baseline"]
    assert checked["observed"]["report_monitor"]["sources"] == [
        "synthetic-barangay",
        "synthetic-ndrrmc",
    ]

    response = start(client, tokens, ready)
    assert response.status_code == 201, response.text
    run = response.json()
    verified = events(client, tokens, run["run_id"], "RuntimeVerified")
    assert len(verified) == 1
    payload = verified[0]["payload"]
    assert payload["launch_sha256"] == ready["launch_sha256"]
    slam = payload["observed"]["uavs"]["uav-1"]["runtime"]["report"]["slam"]
    assert slam["settings_sha256"] == SHIPPED["runtime"]["settings_sha256"]
    configuration = client.get(
        f"/api/v1/runs/{run['run_id']}/configuration", headers=auth(tokens)
    ).json()
    assert configuration["configuration"]["slam"]["runtime"] == SHIPPED["runtime"]
    view = client.get(f"/api/v1/runs/{run['run_id']}/runtime", headers=auth(tokens, "agent"))
    assert view.status_code == 200 and view.json()["matches"] is True
    readback = client.get("/api/v1/fleet/uav-1/runtime", headers=auth(tokens, "agent")).json()
    assert readback["report"]["slam"]["native_tree"] == SHIPPED["runtime"]["native_tree"]


def test_a_configured_run_needs_the_prepared_configuration(client, tokens):
    ready = prepared(client, tokens)
    launch(client, tokens, client.tmp_dir, ready)
    refused(start(client, tokens, ready, launch_sha256=None), "not_ready", "prepare it")

    # The profile changed after preparing: the start refuses the old launch configuration.
    edited = client.put(
        f"/api/v1/run-profiles/{ready['profile_id']}/settings",
        json={
            "expected_revision": 1,
            "settings": settings_body(scenario={"scene_id": "flood-dev-b"}),
        },
        headers=auth(tokens),
    )
    assert edited.status_code == 200
    refused(start(client, tokens, ready), "hash_mismatch", "prepare again")
    problems = verify(client, tokens, ready)["problems"]
    assert problems[0]["component"] == "configuration" and problems[0]["code"] == "mismatch"
    assert client.get("/api/v1/runs", headers=auth(tokens)).json() == []


# --- missing, stale, unavailable or mismatched evidence ----------------------------------------


def _slam(**changes):
    return {"slam": changes}


CASES = {
    # name: (report changes, telemetry changes, component, code, fragment)
    "slam missing": ({"slam": None}, {}, "uav-1.slam", "missing", "launch the SLAM adapter"),
    "slam stale": (_slam(received_age_s=9.0), {}, "uav-1.slam", "stale", "adapter running"),
    "no native output": (
        _slam(native_age_s=None),
        {},
        "uav-1.slam",
        "unavailable",
        "no output yet",
    ),
    "native stale": (_slam(native_age_s=8.0), {}, "uav-1.slam", "stale", "ORB-SLAM3 node"),
    "settings": (
        _slam(settings_sha256="sha256:" + "5" * 64),
        {},
        "uav-1.slam",
        "mismatch",
        "settings_sha256",
    ),
    "calibration": (
        _slam(calibration_sha256="sha256:" + "6" * 64),
        {},
        "uav-1.slam",
        "mismatch",
        "calibration_sha256",
    ),
    "native tree": (_slam(native_tree="0" * 40), {}, "uav-1.slam", "mismatch", "native_tree"),
    "pins": (
        _slam(pins_sha256="sha256:" + "8" * 64),
        {},
        "uav-1.slam",
        "mismatch",
        "pins_sha256",
    ),
    "odometry only": (
        _slam(capabilities={"historical_corrections": "unavailable"}),
        {},
        "uav-1.slam",
        "mismatch",
        "historical_corrections",
    ),
    "no init reference": (
        _slam(init_reference_topic=""),
        {},
        "uav-1.slam",
        "mismatch",
        "init_reference_topic",
    ),
    "other pipeline": (
        _slam(pipeline="vins-fusion stereo-inertial"),
        {},
        "uav-1.slam",
        "mismatch",
        "pipeline",
    ),
    "other uav's adapter": (_slam(uav_id="uav-2"), {}, "uav-1.slam", "mismatch", "uav_id"),
    "world": (
        {"world": {"names": ["argus_flood"], "age_s": 1.0, "error": None}},
        {},
        "uav-1.scenario",
        "mismatch",
        "Gazebo serves argus_flood",
    ),
    "world unread": (
        {"world": {"names": [], "age_s": None, "error": "gz topic -l exited 1"}},
        {},
        "uav-1.scenario",
        "unavailable",
        "gz topic -l exited 1",
    ),
    "world stale": (
        {"world": {"names": ["flood_dev_a_baseline"], "age_s": 40.0, "error": None}},
        {},
        "uav-1.scenario",
        "stale",
        "last read",
    ),
    "namespace": (
        {"px4_namespace": "/uav_2"},
        {},
        "uav-1.executor",
        "mismatch",
        "PX4 namespace",
    ),
    "unhealthy": ({}, {"health_ok": False}, "uav-1.fleet", "unavailable", "health check"),
    "airborne": (
        {},
        {"armed": True, "landed": False},
        "uav-1.fleet",
        "unavailable",
        "not landed",
    ),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_each_missing_stale_unavailable_or_mismatched_input_blocks_the_start(client, tokens, case):
    report_changes, telemetry_changes, component, code, fragment = CASES[case]
    ready = prepared(client, tokens)
    use_monitor(client, client.tmp_dir, ready)
    expected = ready["expected_runtime"]
    telemetry(client, tokens, "uav-1", **telemetry_changes)
    changes = dict(report_changes)
    slam = changes.pop("slam", ...)
    post_runtime(
        client, tokens, "uav-1", runtime_report(client, expected, "uav-1", slam=slam) | changes
    )

    problems = verify(client, tokens, ready)["problems"]
    assert [(p["component"], p["code"]) for p in problems] == [(component, code)]
    assert fragment in problems[0]["detail"]
    refused(start(client, tokens, ready), "not_ready", f"{component}: {code}", fragment)
    assert client.get("/api/v1/runs", headers=auth(tokens)).json() == []


def test_stale_telemetry_and_runtime_block_the_start(client, tokens):
    ready = prepared(client, tokens)
    launch(client, tokens, client.tmp_dir, ready)
    client.clock.now += timedelta(seconds=30)  # neither the executor nor its telemetry reported
    problems = verify(client, tokens, ready)["problems"]
    assert {(p["component"], p["code"]) for p in problems} == {
        ("uav-1.fleet", "stale"),
        ("uav-1.runtime", "stale"),
    }
    refused(start(client, tokens, ready), "not_ready", "uav-1.fleet: stale", "uav-1.runtime: stale")


def test_the_running_report_monitor_must_have_the_profile_filters(client, tokens):
    """#96 decision 2: the profile's report filters are enforced against the running monitor."""

    ready = prepared(
        client, tokens, reports={"monitor_id": "demo", "sources": ["synthetic-ndrrmc"]}
    )
    launch(client, tokens, client.tmp_dir, ready)
    assert verify(client, tokens, ready)["verified"] is True
    use_monitor(client, client.tmp_dir, ready, sources=["synthetic-barangay", "synthetic-ndrrmc"])
    problems = verify(client, tokens, ready)["problems"]
    assert [(p["component"], p["code"]) for p in problems] == [("report_monitor", "mismatch")]
    assert "sources" in problems[0]["detail"]
    refused(start(client, tokens, ready), "not_ready", "report_monitor: mismatch")


def test_runtime_reports_come_only_from_the_uav_executor(client, tokens):
    ready = prepared(client, tokens)
    body = runtime_report(client, ready["expected_runtime"], "uav-1")
    wrong = client.post("/api/v1/executors/uav-1/runtime", json=body, headers=auth(tokens, "uav-2"))
    assert wrong.status_code == 403
    assert post_runtime(client, tokens, "uav-1", body)["accepted"] is True
    older = dict(body, sequence=body["sequence"] - 1)
    assert post_runtime(client, tokens, "uav-1", older)["accepted"] is False
    # A restarted executor (a new instance) counts from the beginning again: accepted.
    restarted = dict(older, executor_instance_id="7b7c1bb2-6d0e-4d79-a3a4-6a3b8cfc0001")
    assert post_runtime(client, tokens, "uav-1", restarted)["accepted"] is True
    readback = client.get("/api/v1/fleet/uav-1/runtime", headers=auth(tokens, "agent")).json()
    assert readback["report"]["executor_instance_id"] == restarted["executor_instance_id"]


# --- the verification-to-start race ------------------------------------------------------------


def test_a_restart_with_other_settings_after_verification_blocks_the_start(client, tokens):
    ready = prepared(client, tokens)
    launch(client, tokens, client.tmp_dir, ready)
    assert verify(client, tokens, ready)["verified"] is True
    # The adapter restarts with a changed tuning value after the operator verified.
    body = runtime_report(
        client,
        ready["expected_runtime"],
        "uav-1",
        slam={"instance_id": "adapter-2", "settings_sha256": "sha256:" + "5" * 64},
    )
    post_runtime(client, tokens, "uav-1", body)
    refused(start(client, tokens, ready), "not_ready", "uav-1.slam: mismatch: settings_sha256")


def test_telemetry_going_stale_after_verification_blocks_the_start(client, tokens):
    ready = prepared(client, tokens)
    launch(client, tokens, client.tmp_dir, ready)
    assert verify(client, tokens, ready)["verified"] is True
    client.clock.now += timedelta(seconds=6)
    post_runtime(
        client, tokens, "uav-1", runtime_report(client, ready["expected_runtime"], "uav-1")
    )
    refused(start(client, tokens, ready), "not_ready", "uav-1.fleet: stale")


def test_a_report_racing_the_start_is_either_checked_or_recorded(client, tokens, monkeypatch):
    """The start's recheck holds the write lock. A mismatching runtime report sent while the
    start is checking waits for it, then lands in the started run as RuntimeChanged: the run
    never starts on evidence it did not record."""

    ready = prepared(client, tokens)
    launch(client, tokens, client.tmp_dir, ready)
    checking = threading.Event()
    real_verify = launch_module.verify

    def slow_verify(*args, **kwargs):
        result = real_verify(*args, **kwargs)
        checking.set()
        time.sleep(0.5)  # the racing report arrives now
        return result

    monkeypatch.setattr(launch_module, "verify", slow_verify)
    mismatched = runtime_report(
        client,
        ready["expected_runtime"],
        "uav-1",
        slam={"instance_id": "adapter-2", "settings_sha256": "sha256:" + "5" * 64},
    )
    results = {}

    def report():
        assert checking.wait(10)
        sent = time.monotonic()
        results["report"] = post_runtime(client, tokens, "uav-1", mismatched)
        results["waited_s"] = time.monotonic() - sent

    racer = threading.Thread(target=report)
    racer.start()
    response = start(client, tokens, ready)
    racer.join(30)
    assert response.status_code == 201, response.text
    assert results["report"]["accepted"] is True
    assert results["waited_s"] > 0.2  # it waited for the start's lock
    run_id = response.json()["run_id"]
    kinds = [e["event_type"] for e in events(client, tokens, run_id)]
    assert kinds.index("RuntimeVerified") < kinds.index("RuntimeChanged")
    changed = events(client, tokens, run_id, "RuntimeChanged")[0]["payload"]
    assert changed["matches"] is False and changed["slam_instance_id"] == "adapter-2"
    assert "settings_sha256" in changed["problems"][0]["detail"]
    view = client.get(f"/api/v1/runs/{run_id}/runtime", headers=auth(tokens)).json()
    assert view["matches"] is False


def test_a_report_landing_before_the_check_is_checked(client, tokens):
    ready = prepared(client, tokens)
    launch(client, tokens, client.tmp_dir, ready)
    assert verify(client, tokens, ready)["verified"] is True
    body = runtime_report(
        client, ready["expected_runtime"], "uav-1", slam={"native_tree": "0" * 40}
    )
    post_runtime(client, tokens, "uav-1", body)
    refused(start(client, tokens, ready), "not_ready", "native_tree")


# --- drift during a run ------------------------------------------------------------------------


def test_drift_during_a_run_is_recorded_and_never_rewrites_the_snapshot(client, tokens):
    ready = prepared(client, tokens)
    launch(client, tokens, client.tmp_dir, ready)
    run = start(client, tokens, ready).json()
    run_id = run["run_id"]
    configuration = client.get(f"/api/v1/runs/{run_id}/configuration", headers=auth(tokens)).json()
    expected = ready["expected_runtime"]

    # The same state again: nothing to record.
    post_runtime(client, tokens, "uav-1", runtime_report(client, expected, "uav-1"))
    assert events(client, tokens, run_id, "RuntimeChanged") == []
    # The adapter restarts with the same configuration: recorded, still matching.
    restart = runtime_report(client, expected, "uav-1", slam={"instance_id": "adapter-2"})
    post_runtime(client, tokens, "uav-1", restart)
    # Then with another configuration, reported twice: recorded once.
    other = {"instance_id": "adapter-3", "settings_sha256": "sha256:" + "5" * 64}
    for _ in range(2):
        post_runtime(client, tokens, "uav-1", runtime_report(client, expected, "uav-1", slam=other))
    changed = [e["payload"] for e in events(client, tokens, run_id, "RuntimeChanged")]
    assert [(c["slam_instance_id"], c["matches"]) for c in changed] == [
        ("adapter-2", True),
        ("adapter-3", False),
    ]
    # The adapter then stops: its identity ages in every report, recorded once as stale.
    for age in (6.0, 8.0, 10.0):
        gone = other | {"received_age_s": age}
        post_runtime(client, tokens, "uav-1", runtime_report(client, expected, "uav-1", slam=gone))
    changed = [e["payload"] for e in events(client, tokens, run_id, "RuntimeChanged")]
    assert len(changed) == 3
    assert [(p["component"], p["code"]) for p in changed[-1]["problems"]] == [
        ("uav-1.slam", "stale")
    ]
    # The mismatched adapter is back.
    post_runtime(client, tokens, "uav-1", runtime_report(client, expected, "uav-1", slam=other))
    view = client.get(f"/api/v1/runs/{run_id}/runtime", headers=auth(tokens)).json()
    assert view["matches"] is False
    assert [p["component"] for p in view["problems"]] == ["uav-1.slam"]
    after = client.get(f"/api/v1/runs/{run_id}/configuration", headers=auth(tokens)).json()
    assert after == configuration

    # After the run ends, reports record nothing more.
    assert client.post(f"/api/v1/runs/{run_id}/end", headers=auth(tokens)).status_code == 200
    post_runtime(client, tokens, "uav-1", runtime_report(client, expected, "uav-1", slam=None))
    assert len(events(client, tokens, run_id, "RuntimeChanged")) == 4


def test_unconfigured_runs_ignore_runtime_reports(client, tokens):
    ready = prepared(client, tokens)
    run = client.post("/api/v1/runs", json={"label": "m1"}, headers=auth(tokens))
    assert run.status_code == 201
    post_runtime(
        client, tokens, "uav-1", runtime_report(client, ready["expected_runtime"], "uav-1")
    )
    kinds = {e["event_type"] for e in events(client, tokens, run.json()["run_id"])}
    assert not kinds & {"RuntimeChanged", "RuntimeVerified"}
    view = client.get(f"/api/v1/runs/{run.json()['run_id']}/runtime", headers=auth(tokens))
    assert view.status_code == 404


def test_problem_details_name_what_to_correct():
    """Every refusal detail names the component and code, so the operator knows what to fix."""

    problem = launch_module.RuntimeProblem("uav-1.slam", "mismatch", "settings_sha256 is x")
    assert re.fullmatch(r"uav-1\.slam: mismatch: settings_sha256 is x", problem.describe())


# --- no SLAM (#190) ------------------------------------------------------------------------------


def test_without_slam_the_launch_has_no_orbslam3_step_and_expects_no_adapter(client, tokens):
    ready = prepared(client, tokens, slam=None)
    assert ready["configuration"]["slam"] is None
    expected = ready["expected_runtime"]
    assert expected["slam"] is None
    # No initialization reference topic: it came from the SLAM runtime.
    assert expected["uavs"] == {"uav-1": {"px4_namespace": "/uav_1"}}
    assert expected["vehicle"] == launch_module.NO_SLAM_VEHICLE == "x500_stereo"
    steps = {step["component"]: step for step in ready["instructions"]}
    assert list(steps) == ["scenario", "report_monitor", "uav-1.px4_executor", "verification"]
    assert "ARGUS_VEHICLE=x500_stereo" in steps["uav-1.px4_executor"]["command"]
    assert "ORB-SLAM3" not in json.dumps(ready["instructions"])
    with_slam = prepared(client, tokens, name="With SLAM")
    assert with_slam["launch_sha256"] != ready["launch_sha256"]


def test_without_slam_a_run_starts_with_no_adapter_and_ignores_one_that_runs(client, tokens):
    orb = prepared(client, tokens, name="With SLAM")["expected_runtime"]
    ready = prepared(client, tokens, slam=None)
    expected = ready["expected_runtime"]
    launch(client, tokens, client.tmp_dir, ready)
    checked = verify(client, tokens, ready)
    assert checked["verified"] is True, checked["problems"]
    assert "uav-1.slam" not in {c["component"] for c in checked["components"]}

    run = start(client, tokens, ready)
    assert run.status_code == 201, run.text
    run_id = run.json()["run_id"]
    view = client.get(f"/api/v1/runs/{run_id}/runtime", headers=auth(tokens)).json()
    assert view["matches"] is True and view["problems"] == []

    # An adapter that runs anyway is neither checked nor drift.
    adapter = slam_identity(orb, "uav-1", {"settings_sha256": "sha256:" + "5" * 64})
    post_runtime(client, tokens, "uav-1", runtime_report(client, expected, "uav-1", slam=adapter))
    assert events(client, tokens, run_id, "RuntimeChanged") == []
    view = client.get(f"/api/v1/runs/{run_id}/runtime", headers=auth(tokens)).json()
    assert view["matches"] is True
    # The executor and the world are still checked: a restart is recorded.
    restarted = runtime_report(client, expected, "uav-1", instance=str(uuid4()))
    post_runtime(client, tokens, "uav-1", restarted)
    changed = [e["payload"] for e in events(client, tokens, run_id, "RuntimeChanged")]
    assert [(c["matches"], c["slam_instance_id"]) for c in changed] == [(True, None)]
    wrong = runtime_report(client, expected, "uav-1", px4_namespace="/uav_2")
    post_runtime(client, tokens, "uav-1", wrong)
    view = client.get(f"/api/v1/runs/{run_id}/runtime", headers=auth(tokens)).json()
    assert [p["component"] for p in view["problems"]] == ["uav-1.executor"]
