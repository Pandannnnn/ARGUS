"""The runtime identity the executor forwards (#97): SLAM adapter identity and Gazebo world."""

import json
import subprocess

from argus_executor.runtime import RuntimeIdentity, gazebo_worlds


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_gazebo_worlds_are_read_from_transport_topics(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/ros/jazzy/opt/gz_math_vendor/lib:/usr/lib/x")
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["env"]["LD_LIBRARY_PATH"]))
        out = "/clock\n/world/flood_dev_a_baseline/clock\n/world/flood_dev_a_baseline/stats\n"
        return subprocess.CompletedProcess(command, 0, out, "")

    assert gazebo_worlds(run) == ["flood_dev_a_baseline"]
    assert calls == [(["gz", "topic", "-l"], "/usr/lib/x")]  # ROS's bundled Gazebo left out


def test_a_failed_gazebo_read_is_reported_not_raised():
    def broken():
        raise RuntimeError("gz topic -l exited 1: no server")

    clock = Clock()
    identity = RuntimeIdentity("/uav_1", worlds=broken, clock=clock)
    identity.read_world()
    world = identity.report()["world"]
    assert world == {"names": [], "age_s": None, "error": "gz topic -l exited 1: no server"}


def test_report_forwards_the_adapter_identity_with_its_age():
    clock = Clock()
    identity = RuntimeIdentity("/uav_1", worlds=lambda: ["argus_flood"], clock=clock)
    first = identity.report()
    assert first["slam"] is None and first["world"]["age_s"] is None
    identity.read_world()
    identity.on_slam_runtime("not json")  # ignored
    identity.on_slam_runtime(json.dumps({"instance_id": "a", "settings_sha256": "sha256:1"}))
    clock.now += 2.5
    report = identity.report()
    assert report["executor_instance_id"] == first["executor_instance_id"]
    assert report["sequence"] == first["sequence"] + 1
    assert report["px4_namespace"] == "/uav_1"
    assert report["world"] == {"names": ["argus_flood"], "age_s": 2.5, "error": None}
    assert report["slam"] == {
        "instance_id": "a",
        "settings_sha256": "sha256:1",
        "received_age_s": 2.5,
    }
    # A new executor process is a new instance.
    assert RuntimeIdentity("/uav_1").instance_id != identity.instance_id
