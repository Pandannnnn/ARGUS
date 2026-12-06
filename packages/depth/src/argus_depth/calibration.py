"""The calibrated, rectified stereo pair the common depth procedure needs.

The procedure reads the rig's ``calibration.json`` (M2-CAM01, #86) and refuses any pair it
cannot treat as rectified: both cameras must share the same pinhole intrinsics with no
distortion, and the right optical frame must be the left one moved along +x only, with no
rotation. Then a left pixel's disparity alone gives its depth, ``Z = fx · baseline / d``.

Pixel convention (OpenCV and ROS ``CameraInfo``): pixel index ``(u, v)`` is centred on
``(u, v)`` in the intrinsics. A detector box uses continuous image coordinates with the
origin at the image's top-left corner, so pixel ``u`` covers ``[u, u + 1)`` there.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from argus_contracts.observations import FrameName, Transform
from pydantic import TypeAdapter

ROTATION_TOLERANCE = 1e-9
TRANSLATION_TOLERANCE_M = 1e-9
_FRAME = TypeAdapter(FrameName)


class CalibrationError(ValueError):
    """The calibration does not describe a rectified pinhole pair."""


@dataclass(frozen=True)
class StereoCalibration:
    fx_px: float
    fy_px: float
    cx_px: float
    cy_px: float
    baseline_m: float
    width_px: int
    height_px: int
    left_frame: str
    right_frame: str
    body_frame: str
    body_to_left: Transform
    """``T_body_left``: the left optical frame's pose in the body frame, from the rig file."""
    sha256: str
    """``sha256:`` of the calibration file's bytes, as ``Observation.calibration_sha256``."""
    rig_id: str

    @property
    def fx_baseline(self) -> float:
        """``fx · baseline`` in pixel-metres: depth is this over the disparity."""

        return self.fx_px * self.baseline_m


def _close(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) <= tolerance


def parse_calibration(raw: bytes) -> StereoCalibration:
    data = json.loads(raw)
    left, right = data["cameras"]["left"], data["cameras"]["right"]
    for camera, name in ((left, "left"), (right, "right")):
        if camera["distortion_model"] != "none" or any(camera["distortion"]):
            raise CalibrationError(f"{name} camera has distortion; rectify first")
    for key in ("width_px", "height_px", "fx_px", "fy_px", "cx_px", "cy_px"):
        if left[key] != right[key]:
            raise CalibrationError(f"left and right {key} differ: not a rectified pair")
    stereo = Transform.model_validate(data["stereo"])
    frames = data["frames"]
    if (stereo.parent_frame, stereo.child_frame) != (frames["left"], frames["right"]):
        raise CalibrationError("the stereo transform must be left → right optical")
    q = stereo.rotation_xyzw
    if not (
        _close(abs(q.w), 1.0, ROTATION_TOLERANCE)
        and max(abs(q.x), abs(q.y), abs(q.z)) <= ROTATION_TOLERANCE
    ):
        raise CalibrationError("the cameras are rotated relative to each other: not rectified")
    t = stereo.translation_m
    if abs(t.y) > TRANSLATION_TOLERANCE_M or abs(t.z) > TRANSLATION_TOLERANCE_M or t.x <= 0:
        raise CalibrationError("the right camera must sit along +x of the left optical frame")
    if not _close(t.x, data["baseline_m"], 1e-6):
        raise CalibrationError("baseline_m disagrees with the stereo translation")
    body_to_left = next(
        (
            Transform.model_validate(e)
            for e in data["extrinsics"]
            if e["parent_frame"] == frames["body"] and e["child_frame"] == frames["left"]
        ),
        None,
    )
    if body_to_left is None:
        raise CalibrationError("no body → left optical extrinsic")
    for frame in (frames["left"], frames["right"], frames["body"]):
        _FRAME.validate_python(frame)
    return StereoCalibration(
        fx_px=float(left["fx_px"]),
        fy_px=float(left["fy_px"]),
        cx_px=float(left["cx_px"]),
        cy_px=float(left["cy_px"]),
        baseline_m=float(t.x),
        width_px=int(left["width_px"]),
        height_px=int(left["height_px"]),
        left_frame=frames["left"],
        right_frame=frames["right"],
        body_frame=frames["body"],
        body_to_left=body_to_left,
        sha256="sha256:" + hashlib.sha256(raw).hexdigest(),
        rig_id=data["rig_id"],
    )


def load_calibration(path: Path) -> StereoCalibration:
    return parse_calibration(Path(path).read_bytes())
