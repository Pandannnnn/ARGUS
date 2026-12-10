"""VINS-Fusion stereo-inertial + loop_fusion configuration from a rig ``calibration.json``.

The rig calibration (#86) is the only source of intrinsics, extrinsics and topics. Tuning
values are upstream's EuRoC stereo-inertial defaults, unchanged, except where the rig differs
(no distortion, 640×480, Gazebo's 9.8 m/s² gravity, known extrinsics and time offset). The IMU
noise values are upstream's too: the simulator's own densities (calibration ``noise``) are
far smaller than any real IMU, and VINS is not tuned on this flight or on any truth.

The result is three files (OpenCV FileStorage YAML): ``vins.yaml``, ``cam0.yaml`` and
``cam1.yaml``, plus a hash over them that the estimator declaration carries.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from argus_slam.common.geometry import Pose

# Upstream config/euroc/euroc_stereo_imu_config.yaml values (VINS-Fusion), unchanged.
UPSTREAM_DEFAULTS = {
    "multiple_thread": 1,
    "max_cnt": 150,
    "min_dist": 30,
    "freq": 10,
    "F_threshold": 1.0,
    "flow_back": 1,
    "max_solver_time": 0.04,
    "max_num_iterations": 8,
    "keyframe_parallax": 10.0,
    "acc_n": 0.1,
    "gyr_n": 0.01,
    "acc_w": 0.001,
    "gyr_w": 0.0001,
}
G_NORM = 9.8  # simulation/worlds/argus_flood.sdf: <gravity>0 0 -9.8</gravity>


def _extrinsic(cal: dict, parent: str, child: str) -> Pose:
    for e in cal["extrinsics"]:
        if e["parent_frame"] == parent and e["child_frame"] == child:
            t, q = e["translation_m"], e["rotation_xyzw"]
            return Pose.of((t["x"], t["y"], t["z"]), (q["x"], q["y"], q["z"], q["w"]))
    raise ValueError(f"calibration has no extrinsic {parent} -> {child}")


def _matrix(p: Pose) -> list[float]:
    x, y, z, w = p.q
    r = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]
    return [*r[0], p.t[0], *r[1], p.t[1], *r[2], p.t[2], 0.0, 0.0, 0.0, 1.0]


def body_to_camera(cal: dict) -> Pose:
    """``T_imu_left``: VINS's body is the rig IMU frame."""

    frames = cal["frames"]
    return _extrinsic(cal, frames["imu"], frames["left"])


def imu_to_base(cal: dict) -> Pose:
    """``T_imu_base``: from the VINS body (rig IMU) to the vehicle body ``base_link``."""

    frames = cal["frames"]
    return _extrinsic(cal, frames["body"], frames["imu"]).inverse()


def _camera_yaml(cam: dict) -> str:
    if cam["distortion_model"] != "none" or any(cam["distortion"]):
        raise ValueError("only the undistorted pinhole rig is supported")
    return (
        "%YAML:1.0\n---\nmodel_type: PINHOLE\ncamera_name: camera\n"
        f"image_width: {cam['width_px']}\nimage_height: {cam['height_px']}\n"
        "distortion_parameters:\n   k1: 0.0\n   k2: 0.0\n   p1: 0.0\n   p2: 0.0\n"
        "projection_parameters:\n"
        f"   fx: {cam['fx_px']}\n   fy: {cam['fy_px']}\n"
        f"   cx: {cam['cx_px']}\n   cy: {cam['cy_px']}\n"
    )


def _opencv_matrix(values: list[float]) -> str:
    body = ", ".join(f"{v:.12g}" for v in values)
    return f"!!opencv-matrix\n   rows: 4\n   cols: 4\n   dt: d\n   data: [{body}]\n"


def render(calibration: dict, output_dir: str) -> dict[str, str]:
    """File name → text of the VINS configuration for this rig."""

    cal = calibration
    left, right = cal["cameras"]["left"], cal["cameras"]["right"]
    if (left["width_px"], left["height_px"]) != (right["width_px"], right["height_px"]):
        raise ValueError("left and right cameras differ in size")
    frames, topics, d = cal["frames"], cal["topics"], UPSTREAM_DEFAULTS
    t_imu_left = _extrinsic(cal, frames["imu"], frames["left"])
    t_imu_right = _extrinsic(cal, frames["imu"], frames["right"])
    vins = f"""%YAML:1.0
# ARGUS M2-VIN01 (#99): generated from calibration {cal.get("rig_id")} ({cal.get("rig_sha256")}).
imu: 1
num_of_cam: 2
imu_topic: "{topics["imu"]}"
image0_topic: "{topics["left_image"]}"
image1_topic: "{topics["right_image"]}"
output_path: "{output_dir}"
cam0_calib: "cam0.yaml"
cam1_calib: "cam1.yaml"
image_width: {left["width_px"]}
image_height: {left["height_px"]}
use_gpu: 0
use_gpu_acc_flow: 0
use_gpu_ceres: 0
estimate_extrinsic: 0
body_T_cam0: {_opencv_matrix(_matrix(t_imu_left))}
body_T_cam1: {_opencv_matrix(_matrix(t_imu_right))}
multiple_thread: {d["multiple_thread"]}
max_cnt: {d["max_cnt"]}
min_dist: {d["min_dist"]}
freq: {d["freq"]}
F_threshold: {d["F_threshold"]}
show_track: 0
flow_back: {d["flow_back"]}
max_solver_time: {d["max_solver_time"]}
max_num_iterations: {d["max_num_iterations"]}
keyframe_parallax: {d["keyframe_parallax"]}
acc_n: {d["acc_n"]}
gyr_n: {d["gyr_n"]}
acc_w: {d["acc_w"]}
gyr_w: {d["gyr_w"]}
g_norm: {G_NORM}
estimate_td: 0
td: 0.0
load_previous_pose_graph: 0
pose_graph_save_path: "{output_dir}/pose_graph/"
save_image: 0
world_frame_id: "vins_world"
body_frame_id: "vins_body"
camera_frame_id: "vins_camera"
"""
    return {"vins.yaml": vins, "cam0.yaml": _camera_yaml(left), "cam1.yaml": _camera_yaml(right)}


def config_sha256(calibration: dict) -> str:
    """Hash of the configuration with the run's output folder left out."""

    files = render(calibration, "<run>")
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode() + b"\0" + files[name].encode() + b"\0")
    return "sha256:" + h.hexdigest()


def write(calibration_path: Path, out_dir: Path, output_dir: str) -> dict:
    cal = json.loads(Path(calibration_path).read_text())
    files = render(cal, output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in sorted(files):
        (out_dir / name).write_text(files[name])
    meta = {
        "calibration": str(calibration_path),
        "calibration_sha256": "sha256:"
        + hashlib.sha256(Path(calibration_path).read_bytes()).hexdigest(),
        "config_sha256": config_sha256(cal),
        "files": sorted(files),
        "upstream_defaults": UPSTREAM_DEFAULTS,
        "g_norm": G_NORM,
    }
    (out_dir / "config.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta
