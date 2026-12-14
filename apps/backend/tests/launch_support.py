"""A controlled launch for configured-run tests (#97): what matching running components report.

Nothing runs: the report monitor is set on the app from the prepared instructions, and
telemetry and runtime reports are posted as the executor would post them. These are
controlled checks only; they do not show that a real runtime matches.
"""

import json
from pathlib import Path
from uuid import uuid4

from argus_backend.features.reports.monitor import Monitor

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CAPABILITIES = {
    "historical_corrections": "native",
    "keyframes": "native",
    "loop_closure": "native",
    "covariance": "unavailable",
}


def auth(tokens, who="operator"):
    return {"Authorization": f"Bearer {tokens[who]}"}


def prepare(client, tokens, profile, revision=None):
    response = client.post(
        f"/api/v1/run-profiles/{profile['profile_id']}/launch-configuration",
        json={"expected_revision": revision},
        headers=auth(tokens),
    )
    return response


def use_monitor(client, tmp_dir: Path, prepared, **changes) -> None:
    """Run the app's report monitor with the prepared filters (as the operator would)."""

    step = next(s for s in prepared["instructions"] if s["component"] == "report_monitor")
    path = tmp_dir / f"monitor-{uuid4().hex[:8]}.json"
    path.write_text(json.dumps(step["config"] | changes))
    client.app.state.report_monitor = Monitor.load(path, client.app.state.zones)


def telemetry(client, tokens, uav, **changes):
    """Fresh, healthy, available telemetry."""

    sequences = client.__dict__.setdefault("sequence", {})
    sequences[uav] = sequences.get(uav, 0) + 1
    body = {
        "sequence": sequences[uav],
        "px4_timestamp_us": sequences[uav] * 1_000_000,
        "position": {"frame_id": "mission_enu", "east_m": 0.0, "north_m": 0.0, "up_m": 0.0},
        "speed_m_s": 0.0,
        "battery_pct": 97.0,
        "armed": False,
        "landed": True,
        "flight_mode": "POSCTL",
        "health_ok": True,
        "preflight_ok": True,
        "execution_id": None,
    } | changes
    response = client.post(
        f"/api/v1/executors/{uav}/telemetry", json=body, headers=auth(tokens, uav)
    )
    assert response.status_code == 200, response.text


def slam_identity(expected, uav_id, changes=None):
    """The adapter identity a matching launch reports (see ``test_launch_configuration`` for
    the same identity computed from the real files by the adapter's own code)."""

    uav, slam = expected["uavs"][uav_id], expected["slam"]
    return {
        "instance_id": "adapter-1",
        "uav_id": uav_id,
        "estimator_instance_id": "orbslam3-a",
        "pipeline": slam["pipeline"],
        "upstream_ref": "UZ-SLAMLab/ORB_SLAM3@4452a3c4ab75+5 ARGUS patches (tree f83934d12f3c)",
        "native_tree": slam["native_tree"],
        "pins_sha256": slam["pins_sha256"],
        "settings_sha256": slam["settings_sha256"],
        "config_sha256": slam["settings_sha256"],
        "calibration_sha256": slam["calibration_sha256"],
        "rig_id": "stereo-v1",
        "rig_sha256": "sha256:" + "7" * 64,
        "wrapper_sha256": "sha256:" + "1" * 64,
        "capabilities": dict(CAPABILITIES),
        "correction_batches": "both",
        "init_reference_topic": uav["init_reference_topic"],
        "native_lines": 120,
        "native_age_s": 0.2,
        "received_age_s": 0.3,
    } | (changes or {})


def runtime_report(client, expected, uav_id, *, instance=None, slam=..., **changes):
    """A runtime report body; ``slam=None`` reports no adapter, a dict replaces its fields.

    With no SLAM selected (#190) a matching launch runs no adapter, so the default is none;
    a dict then is the whole identity of an adapter that runs anyway.
    """

    if expected["slam"] is None and slam is ...:
        slam = None

    instances = client.__dict__.setdefault("instances", {})
    if instance is not None:
        instances[uav_id] = instance
    instance = instances.setdefault(uav_id, str(uuid4()))
    sequences = client.__dict__.setdefault("runtime_sequence", {})
    sequences[uav_id] = sequences.get(uav_id, 0) + 1
    uav = expected["uavs"][uav_id]
    return {
        "executor_instance_id": instance,
        "sequence": sequences[uav_id],
        "px4_namespace": uav["px4_namespace"],
        "world": {"names": [expected["world_name"]], "age_s": 1.0, "error": None},
        "slam": None
        if slam is None
        else slam
        if expected["slam"] is None
        else slam_identity(expected, uav_id, None if slam is ... else slam),
    } | changes


def post_runtime(client, tokens, uav_id, body):
    response = client.post(
        f"/api/v1/executors/{uav_id}/runtime", json=body, headers=auth(tokens, uav_id)
    )
    assert response.status_code == 200, response.text
    return response.json()


def launch(client, tokens, tmp_dir: Path, prepared) -> None:
    """Everything a matching manual launch reports: monitor, telemetry and runtime."""

    use_monitor(client, tmp_dir, prepared)
    expected = prepared["expected_runtime"]
    for uav_id in expected["uavs"]:
        telemetry(client, tokens, uav_id)
        post_runtime(client, tokens, uav_id, runtime_report(client, expected, uav_id))


def verify(client, tokens, prepared, launch_sha256=None):
    response = client.post(
        f"/api/v1/run-profiles/{prepared['profile_id']}/launch-verification",
        json={"launch_sha256": launch_sha256 or prepared["launch_sha256"]},
        headers=auth(tokens),
    )
    assert response.status_code == 200, response.text
    return response.json()


def start(client, tokens, prepared, **extra):
    body = {
        "label": "configured",
        "profile_id": prepared["profile_id"],
        "launch_sha256": prepared["launch_sha256"],
    } | extra
    return client.post("/api/v1/runs", json=body, headers=auth(tokens))
