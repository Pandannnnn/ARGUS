"""M5-REP01 (#89): the input allowlist excludes flight inputs and evaluator truth."""

import json
from dataclasses import replace

import pytest
from argus_replay import inputs
from synth import CAL, ROOT


def test_default_allowlist_is_the_rig_topics_plus_clock():
    allow = inputs.load()
    assert inputs.check_against_calibration(allow, CAL) == []
    assert sorted(allow.topics()) == sorted([*CAL["topics"].values(), "/clock"])
    assert all(s.required for s in allow.streams)
    assert all(s.replay_topic == s.topic for s in allow.streams)


def test_bridge_carries_exactly_the_allowlisted_stereo_topics():
    bridge = (ROOT / "simulation/configs/gz_bridge_stereo.yaml").read_text()
    bridged = {
        line.split('"')[1] for line in bridge.splitlines() if line.startswith("- ros_topic_name")
    }
    assert bridged == set(CAL["topics"].values())
    assert bridged <= set(inputs.load().topics())


def test_initialization_references_are_opt_in_and_never_replayed_on_px4_names():
    allow = inputs.load(with_init_refs=True)
    refs = [s for s in allow.streams if s.role == "initialization_reference"]
    assert refs and all(not s.required for s in refs)
    assert all("/fmu/out/" in s.topic and "/fmu/" not in s.replay_topic for s in refs)
    assert all(s.stamp == "px4_timestamp_us" for s in refs)


@pytest.mark.parametrize(
    "topic",
    [
        "/uav_1/fmu/in/vehicle_command",
        "/uav_1/fmu/in/trajectory_setpoint",
        "/world/argus_flood/pose/info",
        "/model/x500/odometry",
        "/uav_1/groundtruth",
        "/tf",
    ],
)
def test_flight_inputs_and_simulator_truth_are_refused(topic):
    allow = inputs.load()
    bad = replace(allow.streams[0], topic=topic, replay_topic=topic, stream="extra")
    with pytest.raises(inputs.InputError, match="forbidden"):
        inputs.validate(replace(allow, streams=(*allow.streams, bad)))


def test_a_replay_topic_on_a_px4_name_is_refused():
    allow = inputs.load(with_init_refs=True)
    ref = next(s for s in allow.streams if s.role == "initialization_reference")
    bad = replace(ref, replay_topic=ref.topic)
    streams = tuple(bad if s is ref else s for s in allow.streams)
    with pytest.raises(inputs.InputError, match="replay topic"):
        inputs.validate(replace(allow, streams=streams))


def test_an_allowlist_without_required_imu_or_calibration_is_refused(tmp_path):
    doc = json.loads(inputs.DEFAULT_INPUTS.read_text())
    doc["streams"] = [s for s in doc["streams"] if s["role"] != "imu"]
    path = tmp_path / "inputs.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(inputs.InputError, match="imu"):
        inputs.load(path)


def test_calibration_topic_drift_is_reported():
    cal = json.loads(json.dumps(CAL))
    cal["topics"]["imu"] = "/uav_1/stereo/imu_renamed"
    problems = inputs.check_against_calibration(inputs.load(), cal)
    assert any("imu_renamed" in p for p in problems)
