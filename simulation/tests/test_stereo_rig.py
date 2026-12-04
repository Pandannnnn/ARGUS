"""M2-CAM01 (#86): the stereo rig model, its calibration and the no-simulator-truth audit."""

import importlib.util
import json
import math
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name: str):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "simulation" / "scripts" / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = load("generate_stereo_rig")
RIG = json.loads(gen.DEFAULT_RIG.read_text())
CALIBRATION = json.loads((ROOT / "simulation/models/x500_stereo/calibration.json").read_text())


def test_committed_model_calibration_and_bridge_match_the_rig_file():
    for path, text in gen.outputs(gen.DEFAULT_RIG).items():
        assert path.read_text() == text, f"{path.name} is stale; run generate_stereo_rig.py"


def test_the_starting_rig_is_the_approved_one():
    cam, imu = RIG["cameras"], RIG["imu"]
    assert (cam["width_px"], cam["height_px"], cam["rate_hz"]) == (640, 480, 20)
    assert (cam["horizontal_fov_deg"], cam["baseline_m"], RIG["mount"]["pitch_down_deg"]) == (
        90.0,
        0.25,
        45.0,
    )
    assert imu["rate_hz"] == 200 and RIG["vehicle"]["base_model"] == "x500"


def pose(child: str) -> dict:
    return next(e for e in CALIBRATION["extrinsics"] if e["child_frame"].endswith(child))


@pytest.mark.parametrize("side", ["left", "right"])
def test_cameras_look_forward_and_down_with_optical_axes(side):
    transform = pose(f"{side}_camera_optical")
    q = tuple(transform["rotation_xyzw"][k] for k in "xyzw")
    view = gen.quat_rotate(q, (0, 0, 1))  # optical z
    right = gen.quat_rotate(q, (1, 0, 0))  # optical x
    down = gen.quat_rotate(q, (0, 1, 0))  # optical y
    s = math.sqrt(0.5)
    assert view == pytest.approx((s, 0, -s), abs=1e-6)  # 45° below the body's forward axis
    assert right == pytest.approx((0, -1, 0), abs=1e-6)  # image right = the body's right (FLU -y)
    assert down == pytest.approx((-s, 0, -s), abs=1e-6)


def test_baseline_intrinsics_and_stereo_extrinsic():
    left, right = pose("left_camera_optical"), pose("right_camera_optical")
    gap = left["translation_m"]["y"] - right["translation_m"]["y"]
    assert gap == pytest.approx(RIG["cameras"]["baseline_m"])
    assert CALIBRATION["stereo"]["translation_m"] == {"x": 0.25, "y": 0.0, "z": 0.0}
    k = CALIBRATION["cameras"]["left"]
    assert (k["fx_px"], k["fy_px"], k["cx_px"], k["cy_px"]) == (320.0, 320.0, 320.0, 240.0)
    assert CALIBRATION["frames"]["left"] == "uav_1/left_camera_optical"


def test_vision_cones_are_hidden_from_the_cameras():
    sdf = (ROOT / "simulation/models/x500_stereo/model.sdf").read_text()
    cones = re.findall(
        r'<visual name="(\w+)_vision_cone">.*?<visibility_flags>(\d+)</visibility_flags>', sdf, re.S
    )
    masks = re.findall(r"<visibility_mask>(\d+)</visibility_mask>", sdf)
    assert [side for side, _ in cones] == ["left", "right"]
    assert len(masks) == 2
    assert all(int(flag) & int(mask) == 0 for _, flag in cones for mask in masks)


def test_the_bridges_never_carry_simulator_truth():
    """ADR 0026: no Gazebo pose, odometry or ground truth reaches ARGUS as an input."""

    forbidden = re.compile(
        r"pose/info|dynamic_pose|odometry|groundtruth|ground_truth|/model/[^\"]*/pose", re.I
    )
    for config in (ROOT / "simulation/configs").glob("gz_bridge_*.yaml"):
        assert not forbidden.search(config.read_text()), config.name
    executor = ROOT / "runtime/ros2_ws/src/argus_executor/argus_executor"
    for source in executor.glob("*.py"):
        assert "groundtruth" not in source.read_text(), source.name
