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


def test_imu_to_camera_extrinsics_compose_to_the_body_to_camera_ones():
    """ORB-SLAM3 (IMU.T_b_c1) and VINS-Fusion (body_T_cam0/1) take IMU → camera transforms."""

    def as_transform(entry: dict) -> dict:
        return {
            "t": tuple(entry["translation_m"][k] for k in "xyz"),
            "q": tuple(entry["rotation_xyzw"][k] for k in "xyzw"),
        }

    body_imu = as_transform(pose("stereo_imu"))
    half = RIG["cameras"]["baseline_m"] / 2
    for side, y in (("left", half), ("right", -half)):
        imu_camera = next(
            e
            for e in CALIBRATION["extrinsics"]
            if e["parent_frame"] == "uav_1/stereo_imu"
            and e["child_frame"].startswith(f"uav_1/{side}")
        )
        assert imu_camera["translation_m"] == {"x": 0.0, "y": y, "z": 0.0}
        composed = gen.compose(body_imu, as_transform(imu_camera))
        body_camera = as_transform(
            next(
                e
                for e in CALIBRATION["extrinsics"]
                if e["parent_frame"] == "uav_1/base_link"
                and e["child_frame"] == f"uav_1/{side}_camera_optical"
            )
        )
        assert composed["t"] == pytest.approx(body_camera["t"], abs=1e-6)
        assert composed["q"] == pytest.approx(body_camera["q"], abs=1e-6)


def test_imu_noise_densities_are_the_per_sample_stddev_over_root_rate():
    noise, rate = CALIBRATION["noise"], RIG["imu"]["rate_hz"]
    assert noise["gyro_noise_density_rad_s_sqrt_hz"] == pytest.approx(
        noise["gyro_stddev_rad_s"] / math.sqrt(rate)
    )
    assert noise["accel_noise_density_m_s2_sqrt_hz"] == pytest.approx(
        noise["accel_stddev_m_s2"] / math.sqrt(rate)
    )


def test_vision_cones_are_the_rectangular_view_frustum():
    obj = (ROOT / "simulation/models/x500_stereo/meshes/frustum.obj").read_text()
    vertices = [
        tuple(map(float, line.split()[1:])) for line in obj.splitlines() if line[:2] == "v "
    ]
    assert vertices[0] == (0.0, 0.0, 0.0)  # apex at the camera
    k, length = CALIBRATION["cameras"]["left"], RIG["vision_cones"]["length_m"]
    for x, y, z in vertices[1:]:
        assert x == pytest.approx(length)
        assert abs(y) / x == pytest.approx((k["width_px"] / 2) / k["fx_px"], abs=1e-6)  # 45°
        assert abs(z) / x == pytest.approx((k["height_px"] / 2) / k["fy_px"], abs=1e-6)  # 36.9°
    sdf = (ROOT / "simulation/models/x500_stereo/model.sdf").read_text()
    assert sdf.count("<uri>model://x500_stereo/meshes/frustum.obj</uri>") == 2


stream = load("check_stereo_stream")


def recording(image_ns: list[int], imu_ns: list[int]):
    rec = stream.Recorder()
    for side in ("left", "right"):
        rec.images[side] = [(s, f"uav_1/{side}_camera_optical", "rgb8", 640, 480) for s in image_ns]
    rec.imu = [(s, "uav_1/stereo_imu") for s in imu_ns]
    rec.clock = list(imu_ns)
    return rec


def test_imu_bracketing_needs_samples_on_both_sides_of_the_image():
    assert stream.brackets([0, 5_000_000], 4_000_000, 10e6)
    assert stream.brackets([4_000_000], 4_000_000, 10e6)  # a sample at the image stamp
    assert not stream.brackets([0, 2_000_000], 4_000_000, 10e6)  # nothing after the image
    assert not stream.brackets([6_000_000], 4_000_000, 10e6)  # nothing before it
    assert not stream.brackets([0, 20_000_000], 4_000_000, 10e6)  # too far after it


def test_stream_check_fails_on_an_imu_gap_after_an_image_and_on_an_empty_bag():
    images = list(range(0, 6 * 10**9, 50_000_000))
    imu = list(range(0, 6 * 10**9, 5_000_000))
    clean = stream.check(recording(images, imu), CALIBRATION)["checks"]
    assert clean["imu_brackets_every_pair"]
    gap = 4_000_000_000  # an image with IMU samples before it but none for 30 ms after it
    holed = [s for s in imu if not gap <= s < gap + 30_000_000]
    assert not stream.check(recording(images, holed), CALIBRATION)["checks"][
        "imu_brackets_every_pair"
    ]
    empty = stream.check(stream.Recorder(), CALIBRATION)
    assert empty["passed"] is False
