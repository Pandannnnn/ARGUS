"""The launch file hands the executor correctly typed parameters and git-ignored defaults."""

import importlib.util
from pathlib import Path

import pytest

launch = pytest.importorskip("launch")
launch_ros = pytest.importorskip("launch_ros")

from launch import LaunchContext  # noqa: E402
from launch.actions import DeclareLaunchArgument  # noqa: E402
from launch_ros.actions import Node  # noqa: E402
from launch_ros.utilities import evaluate_parameters  # noqa: E402

LAUNCH_FILE = Path(__file__).parents[1] / "launch" / "executor.launch.py"


def executor_parameters(**overrides: str) -> dict:
    spec = importlib.util.spec_from_file_location("executor_launch", LAUNCH_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    description = module.generate_launch_description()
    context = LaunchContext()
    for entity in description.entities:
        if isinstance(entity, DeclareLaunchArgument):
            context.launch_configurations[entity.name] = entity.default_value[0].text
    context.launch_configurations.update(overrides)
    (node,) = [
        e
        for e in description.entities
        if isinstance(e, Node) and e.node_package == "argus_executor"
    ]
    merged: dict = {}
    # launch_ros keeps the normalized parameters private; evaluate them as `ros2 launch` would.
    for parameters in evaluate_parameters(context, node._Node__parameters):
        merged.update(parameters)
    return merged


def test_whole_number_limits_arrive_as_doubles():
    parameters = executor_parameters(max_speed_m_s="5", link_timeout_s="10", min_battery_pct="60")
    for name in (
        "max_speed_m_s",
        "max_altitude_m",
        "min_battery_pct",
        "origin_tolerance_m",
        "link_timeout_s",
    ):
        assert isinstance(parameters[name], float), name
    assert parameters["max_speed_m_s"] == 5.0 and parameters["min_battery_pct"] == 60.0


def test_default_journal_and_trace_live_in_the_ignored_data_folder():
    parameters = executor_parameters()
    assert parameters["journal_path"].startswith("data/executor/")
    assert parameters["run_dir"] == "data/executor"
    assert parameters["use_sim_time"] is True


def test_observation_journal_is_off_by_default_and_typed():
    parameters = executor_parameters()
    for name in ("detector_run", "depth_run", "slam_run", "annotation_run", "calibration"):
        assert parameters.get(name, "") == "", name
    assert parameters["observation_journal_path"].startswith("data/executor/")
    assert parameters["observation_buffer_gb"] == 2.0
    assert parameters["airborne_gate"] is True
    parameters = executor_parameters(detector_run="/tmp/det", observation_buffer_gb="1")
    assert parameters["detector_run"] == "/tmp/det"
    assert parameters["observation_buffer_gb"] == 1.0
