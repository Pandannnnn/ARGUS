"""The external console's extra executor launch arguments (M2-QA01, #101)."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("console", ROOT / "docker/simulation-console.py")
console = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(console)


def test_extra_launch_arguments_pass_the_observation_journal_folders():
    text = (
        "detector_run:=/data/runs/qa01/det slam_run:=/data/runs/qa01/slam "
        "observation_journal_path:=/data/runs/qa01/stack/executor/observation-journal.sqlite"
    )
    assert console.extra_launch_arguments(text) == text.split()
    assert console.extra_launch_arguments("") == []
    assert console.extra_launch_arguments("depth_run:=") == ["depth_run:="]


@pytest.mark.parametrize("text", ["--foo", "detector_run /x", "a:=b; rm -rf /", "Api_url:=x"])
def test_anything_but_name_value_pairs_is_refused(text):
    with pytest.raises(ValueError):
        console.extra_launch_arguments(text)


def test_the_executor_launch_file_declares_every_journal_argument():
    launch = (ROOT / "runtime/ros2_ws/src/argus_executor/launch/executor.launch.py").read_text()
    for name in (
        "detector_run",
        "depth_run",
        "slam_run",
        "annotation_run",
        "calibration",
        "observation_journal_path",
    ):
        assert f'"{name}": (' in launch
