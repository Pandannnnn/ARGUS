"""ORB-SLAM3 stereo-inertial settings from the rig's ``calibration.json`` (M3-ORB01, #90).

The rig's calibration is the only source of camera and IMU values: intrinsics, baseline, the
IMU-to-left-camera transform and the IMU noise densities come from it unchanged. The values
it does not model are ORB-SLAM3 tuning choices and are listed in :data:`TUNING`, each with its
reason; they do not change the sensor inputs.

Conventions. ``calibration.json`` stores ``T_parent_child`` (the pose of the child frame in the
parent frame), quaternions as ``x, y, z, w``. ORB-SLAM3's ``IMU.T_b_c1`` is the transform from
the left camera to the body (IMU) frame, ``p_b = T_b_c1 p_c1``: that is ``T_imu_left``.
"""

import hashlib
import json
import math
from pathlib import Path
from typing import Any

SCHEMA = "argus-orbslam3-settings/v1"

# ORB-SLAM3 values the calibration does not determine. Each is a tuning choice, not a sensor
# change; the README and the evidence record list them.
TUNING: dict[str, tuple[Any, str]] = {
    "IMU.GyroWalk": (
        1.0e-5,
        "The rig models no bias random walk (calibration: zero bias). ORB-SLAM3 needs a "
        "positive walk; a small value keeps the bias nearly fixed.",
    ),
    "IMU.AccWalk": (
        1.0e-4,
        "As IMU.GyroWalk, for the accelerometer.",
    ),
    "IMU.fastInit": (
        1,
        "Skip ORB-SLAM3's stereo-inertial start gate, which waits for a 0.5 m/s^2 change of "
        "mean acceleration between consecutive frames: the smooth simulated flight never gave "
        "one before landing (M3-ORB01 run tune-f10-3). Exposed by an ARGUS settings patch.",
    ),
    "Stereo.ThDepth": (
        60.0,
        "Close/far threshold in baselines (60 x 0.25 m = 15 m), the EuRoC example value.",
    ),
    "ORBextractor.nFeatures": (1200, "ORB-SLAM3's stereo example value for a 752x480 image."),
    "ORBextractor.scaleFactor": (1.2, "ORB-SLAM3 default."),
    "ORBextractor.nLevels": (8, "ORB-SLAM3 default."),
    "ORBextractor.iniThFAST": (20, "ORB-SLAM3 default."),
    "ORBextractor.minThFAST": (7, "ORB-SLAM3 default."),
}


def quat_to_matrix(x: float, y: float, z: float, w: float) -> list[list[float]]:
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if abs(n - 1.0) > 1e-6:
        raise ValueError(f"quaternion is not unit length (norm {n:.9f})")
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]


def _extrinsic(cal: dict, parent: str, child: str) -> dict:
    for e in cal["extrinsics"]:
        if e["parent_frame"] == parent and e["child_frame"] == child:
            return e
    raise ValueError(f"calibration has no extrinsic {parent} -> {child}")


def homogeneous(e: dict) -> list[list[float]]:
    q = e["rotation_xyzw"]
    t = e["translation_m"]
    r = quat_to_matrix(q["x"], q["y"], q["z"], q["w"])
    return [r[0] + [t["x"]], r[1] + [t["y"]], r[2] + [t["z"]], [0.0, 0.0, 0.0, 1.0]]


def build(cal: dict) -> dict[str, Any]:
    """The ORB-SLAM3 settings as an ordered mapping, refusing calibrations it cannot express."""

    frames = cal["frames"]
    left, right = cal["cameras"]["left"], cal["cameras"]["right"]
    for name, cam in (("left", left), ("right", right)):
        if cam["distortion_model"] != "none" or any(cam["distortion"]):
            raise ValueError(f"{name} camera is distorted; the Rectified model needs none")
    if any(
        left[k] != right[k] for k in ("width_px", "height_px", "fx_px", "fy_px", "cx_px", "cy_px")
    ):
        raise ValueError("left and right intrinsics differ; the Rectified model needs equal ones")
    stereo = cal["stereo"]
    if (stereo["parent_frame"], stereo["child_frame"]) != (frames["left"], frames["right"]):
        raise ValueError("stereo transform must be left -> right")
    q = stereo["rotation_xyzw"]
    t = stereo["translation_m"]
    if abs(q["w"]) < 1 - 1e-9 or abs(t["y"]) > 1e-9 or abs(t["z"]) > 1e-9:
        raise ValueError("stereo pair is not rectified (rotation or off-axis baseline)")
    if abs(t["x"] - cal["baseline_m"]) > 1e-9 or t["x"] <= 0:
        raise ValueError("baseline must equal the left -> right x translation")
    noise = cal["noise"]
    t_imu_left = homogeneous(_extrinsic(cal, frames["imu"], frames["left"]))

    s: dict[str, Any] = {
        "File.version": "1.0",
        "Camera.type": "Rectified",
        "Camera1.fx": left["fx_px"],
        "Camera1.fy": left["fy_px"],
        "Camera1.cx": left["cx_px"],
        "Camera1.cy": left["cy_px"],
        "Stereo.b": cal["baseline_m"],
        "Camera.width": left["width_px"],
        "Camera.height": left["height_px"],
        "Camera.fps": int(cal["rates_hz"]["cameras"]),
        "Camera.RGB": 1,  # the replayed images are rgb8
        "Stereo.ThDepth": TUNING["Stereo.ThDepth"][0],
        "IMU.T_b_c1": t_imu_left,
        "IMU.NoiseGyro": noise["gyro_noise_density_rad_s_sqrt_hz"],
        "IMU.NoiseAcc": noise["accel_noise_density_m_s2_sqrt_hz"],
        "IMU.GyroWalk": TUNING["IMU.GyroWalk"][0],
        "IMU.AccWalk": TUNING["IMU.AccWalk"][0],
        "IMU.Frequency": float(cal["rates_hz"]["imu"]),
        "IMU.fastInit": TUNING["IMU.fastInit"][0],
    }
    for key in (
        "ORBextractor.nFeatures",
        "ORBextractor.scaleFactor",
        "ORBextractor.nLevels",
        "ORBextractor.iniThFAST",
        "ORBextractor.minThFAST",
    ):
        s[key] = TUNING[key][0]
    # Required by ORB-SLAM3's settings reader even though the headless build draws nothing.
    s.update(
        {
            "Viewer.KeyFrameSize": 0.05,
            "Viewer.KeyFrameLineWidth": 1.0,
            "Viewer.GraphLineWidth": 0.9,
            "Viewer.PointSize": 2.0,
            "Viewer.CameraSize": 0.08,
            "Viewer.CameraLineWidth": 3.0,
            "Viewer.ViewpointX": 0.0,
            "Viewer.ViewpointY": -0.7,
            "Viewer.ViewpointZ": -1.8,
            "Viewer.ViewpointF": 500.0,
        }
    )
    return s


def _value(v: Any) -> str:
    if isinstance(v, str):
        return f'"{v}"'
    if isinstance(v, bool):
        return str(int(v))
    if isinstance(v, int):
        return str(v)
    return repr(float(v))


def to_yaml(settings: dict[str, Any], header: str) -> str:
    lines = ["%YAML:1.0", ""]
    lines += [f"# {h}" if h else "#" for h in header.splitlines()]
    lines.append("")
    for k, v in settings.items():
        if isinstance(v, list):
            flat = ", ".join(repr(float(x)) for row in v for x in row)
            lines += [
                f"{k}: !!opencv-matrix",
                "  rows: 4",
                "  cols: 4",
                "  dt: f",
                f"  data: [{flat}]",
            ]
        else:
            lines.append(f"{k}: {_value(v)}")
    return "\n".join(lines) + "\n"


def _parse(value: str) -> Any:
    for kind in (int, float):
        try:
            return kind(value)
        except ValueError:
            pass
    return value


def render(calibration_path: Path, overrides: dict[str, str] | None = None) -> tuple[str, dict]:
    """The settings YAML and its provenance. ``overrides`` may change tuning keys only."""

    raw = calibration_path.read_bytes()
    cal = json.loads(raw)
    settings = build(cal)
    applied: dict[str, Any] = {}
    for key, value in (overrides or {}).items():
        if key not in TUNING:
            raise ValueError(
                f"{key} is not a tuning value; calibration values cannot be overridden"
            )
        settings[key] = applied[key] = _parse(value)
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    header = (
        "ORB-SLAM3 stereo-inertial settings generated by experiments/slam/orbslam3/orb01.py\n"
        f"from the rig calibration {cal['rig_id']} ({digest}).\n"
        "Do not edit: regenerate. Tuning values not given by the calibration are listed in\n"
        "argus_orb01/settings.py (TUNING)." + (f"\nTuning overrides: {applied}" if applied else "")
    )
    text = to_yaml(settings, header)
    meta = {
        "schema": SCHEMA,
        "calibration_sha256": digest,
        "rig_id": cal["rig_id"],
        "settings_sha256": "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
        "tuning": {k: {"value": v, "reason": r} for k, (v, r) in TUNING.items()},
        "overrides": applied,
    }
    return text, meta
