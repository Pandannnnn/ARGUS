#!/usr/bin/env python3
"""M2-CAM01 (#86): verify the stereo rig's model calibration against rendered checkerboards.

    PYTHONNOUSERSITE=1 python3 simulation/scripts/check_stereo_calibration.py --out <dir>

Starts a headless Gazebo world with the x500_stereo model held static (pitched nose-up so the
rig looks level) and a checkerboard, moves the board through fixed poses, grabs matching
left/right frames over Gazebo transport and runs OpenCV stereo calibration. The estimates are
compared with simulation/models/x500_stereo/calibration.json (the model values) within the
tolerances below, and <out>/calibration-check.json records both and the verdict.

Run with the system Python (OpenCV, NumPy 1.x, gz.transport13) and PYTHONNOUSERSITE=1 when a
user-site NumPy 2 would shadow the one OpenCV was built against. Needs gz_harmonic_env.sh and,
for the GPU, gpu_render_env.sh sourced (ARGUS_GZ_RENDER_PLUGIN).
"""

import argparse
import json
import math
import os
import subprocess
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.image_pb2 import Image
from gz.msgs10.pose_pb2 import Pose
from gz.transport13 import Node

ROOT = Path(__file__).resolve().parents[2]
CALIBRATION = ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json"
PX4_MODELS = Path(os.environ.get("ARGUS_DEPS", Path.home() / "argus-deps")) / (
    "PX4-Autopilot/Tools/simulation/gz/models"
)
WORLD = "stereo_calibration"
SQUARES = (9, 7)  # squares across, down
SQUARE_M = 0.12
TOLERANCE = {"focal_rel": 0.01, "principal_px": 2.0, "baseline_rel": 0.01, "rotation_deg": 0.25}
RIG_HEIGHT_M = 2.0
# Board poses in front of the level rig: distance (m), lateral and vertical offsets (m), tilt (deg).
BOARD_POSES = [
    (2.0, 0.0, 0.0, 0, 0),
    (2.0, -0.5, 0.2, 20, 0),
    (2.0, 0.5, -0.2, -20, 0),
    (2.4, 0.0, 0.4, 0, 25),
    (2.4, 0.0, -0.4, 0, -25),
    (2.8, -0.7, 0.0, 30, 10),
    (2.8, 0.7, 0.0, -30, -10),
    (3.2, 0.0, 0.0, 15, 15),
    (1.8, -0.3, -0.3, -15, 20),
    (1.8, 0.3, 0.3, 15, -20),
    (3.0, -0.9, 0.3, 25, 0),
    (3.0, 0.9, -0.3, -25, 0),
    (2.2, 0.0, 0.0, 35, 0),
    (2.6, 0.2, -0.2, 0, 30),
    (2.6, -0.2, 0.2, 0, -30),
]


def board_sdf() -> str:
    cols, rows = SQUARES
    tiles = []
    for i in range(cols):
        for j in range(rows):
            shade = "0.02 0.02 0.02" if (i + j) % 2 == 0 else "0.95 0.95 0.95"
            y = (i - (cols - 1) / 2) * SQUARE_M
            z = ((rows - 1) / 2 - j) * SQUARE_M
            tiles.append(
                f'<visual name="t_{i}_{j}"><pose>0 {y:.4f} {z:.4f} 0 0 0</pose><geometry><box>'
                f"<size>0.002 {SQUARE_M} {SQUARE_M}</size></box></geometry><material>"
                f"<ambient>{shade} 1</ambient><diffuse>{shade} 1</diffuse><emissive>{shade} 1</emissive>"
                f"</material></visual>"
            )
    margin = (
        f'<visual name="margin"><pose>-0.003 0 0 0 0 0</pose><geometry><box><size>0.002 '
        f"{(cols + 2) * SQUARE_M} {(rows + 2) * SQUARE_M}</size></box></geometry><material>"
        f"<ambient>0.95 0.95 0.95 1</ambient><diffuse>0.95 0.95 0.95 1</diffuse>"
        f"<emissive>0.95 0.95 0.95 1</emissive></material></visual>"
    )
    return (
        f'<model name="checkerboard"><static>true</static><pose>3 0 {RIG_HEIGHT_M} 0 0 3.14159265</pose>'
        f'<link name="link">{"".join(tiles)}{margin}</link></model>'
    )


def world_sdf(render: str) -> str:
    return f"""<?xml version="1.0"?>
<sdf version="1.11">
  <world name="{WORLD}">
    <physics type="ode"><max_step_size>0.004</max_step_size><real_time_factor>1.0</real_time_factor></physics>
    <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
    <plugin filename="gz-sim-imu-system" name="gz::sim::systems::Imu"/>
    <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"><render_engine>{render}</render_engine></plugin>
    <scene><ambient>0.9 0.9 0.9 1</ambient><background>0.5 0.5 0.5 1</background><shadows>false</shadows></scene>
    <light name="sun" type="directional"><pose>0 0 10 0 0 0</pose><direction>0.2 0.1 -0.9</direction>
      <diffuse>0.9 0.9 0.9 1</diffuse><cast_shadows>false</cast_shadows></light>
    <include>
      <uri>model://x500_stereo</uri>
      <name>rig</name>
      <static>true</static>
      <pose>0 0 {RIG_HEIGHT_M} 0 -0.785398163 0</pose>
    </include>
    {board_sdf()}
  </world>
</sdf>
"""


def rpy_quat(roll: float, pitch: float, yaw: float) -> tuple:
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return (
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
        cr * cp * cy + sr * sp * sy,
    )


class Frames:
    """Latest left/right frames from Gazebo transport, keyed by simulation stamp."""

    def __init__(self, node: Node, topics: dict) -> None:
        self.lock = threading.Lock()
        self.frames: dict[str, dict[int, np.ndarray]] = {"left": {}, "right": {}}
        for side in ("left", "right"):
            node.subscribe(Image, topics[f"{side}_image"], lambda msg, s=side: self.on(s, msg))

    def on(self, side: str, msg: Image) -> None:
        stamp = msg.header.stamp.sec * 10**9 + msg.header.stamp.nsec
        pixels = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.width, 3)
        with self.lock:
            self.frames[side][stamp] = pixels.copy()
            for old in sorted(self.frames[side])[:-30]:
                del self.frames[side][old]

    def pair_after(
        self, stamp_ns: int, timeout_s: float = 10.0
    ) -> tuple[int, np.ndarray, np.ndarray]:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            with self.lock:
                common = sorted(set(self.frames["left"]) & set(self.frames["right"]))
                common = [s for s in common if s > stamp_ns]
                if common:
                    s = common[0]
                    return s, self.frames["left"][s], self.frames["right"][s]
            time.sleep(0.05)
        raise TimeoutError("no matching left/right frame pair")

    def latest_stamp(self) -> int:
        with self.lock:
            return max(self.frames["left"], default=0)


def capture(out: Path, render: str) -> list[tuple[np.ndarray, np.ndarray]]:
    calibration = json.loads(CALIBRATION.read_text())
    world_path = out / "stereo_calibration.sdf"
    world_path.write_text(world_sdf(render))
    env = os.environ | {
        "GZ_IP": "127.0.0.1",
        "GZ_PARTITION": f"argus_calib_{os.getpid()}",
        "GZ_SIM_RESOURCE_PATH": f"{PX4_MODELS}:{ROOT / 'simulation' / 'models'}",
    }
    os.environ.update({k: env[k] for k in ("GZ_IP", "GZ_PARTITION")})
    server = subprocess.Popen(
        [
            "gz",
            "sim",
            "-s",
            "-r",
            "--headless-rendering",
            "--render-engine-server",
            render,
            str(world_path),
        ],
        env=env,
        stdout=(out / "gz.log").open("w"),
        stderr=subprocess.STDOUT,
    )
    pairs = []
    try:
        node = Node()
        frames = Frames(node, calibration["topics"])
        deadline = time.monotonic() + 90
        while frames.latest_stamp() == 0 and time.monotonic() < deadline:
            time.sleep(0.5)
        for k, (dist, lateral, vertical, yaw_deg, tilt_deg) in enumerate(BOARD_POSES):
            pose = Pose(name="checkerboard")
            pose.position.x, pose.position.y, pose.position.z = (
                dist,
                lateral,
                RIG_HEIGHT_M + vertical,
            )
            qx, qy, qz, qw = rpy_quat(0.0, math.radians(tilt_deg), math.pi + math.radians(yaw_deg))
            pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w = (
                qx,
                qy,
                qz,
                qw,
            )
            for _attempt in range(5):
                ok, _ = node.request(f"/world/{WORLD}/set_pose", pose, Pose, Boolean, 5000)
                if ok:
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError("set_pose failed five times")
            time.sleep(0.6)
            _, left, right = frames.pair_after(frames.latest_stamp())
            cv2.imwrite(str(out / f"pair_{k:02d}_left.png"), cv2.cvtColor(left, cv2.COLOR_RGB2BGR))
            cv2.imwrite(
                str(out / f"pair_{k:02d}_right.png"), cv2.cvtColor(right, cv2.COLOR_RGB2BGR)
            )
            pairs.append((left, right))
    finally:
        server.terminate()
        server.wait(timeout=20)
    return pairs


def calibrate(pairs: list[tuple[np.ndarray, np.ndarray]]) -> dict:
    cols, rows = SQUARES
    pattern = (cols - 1, rows - 1)  # inner corners
    grid = np.zeros((pattern[0] * pattern[1], 3), np.float32)
    grid[:, :2] = np.mgrid[0 : pattern[0], 0 : pattern[1]].T.reshape(-1, 2) * SQUARE_M
    objects, lefts, rights, size = [], [], [], None
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 1e-4)
    for left, right in pairs:
        gl, gr = (cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) for img in (left, right))
        size = gl.shape[::-1]
        found_l, cl = cv2.findChessboardCorners(gl, pattern)
        found_r, cr = cv2.findChessboardCorners(gr, pattern)
        if not (found_l and found_r):
            continue
        objects.append(grid)
        lefts.append(cv2.cornerSubPix(gl, cl, (5, 5), (-1, -1), criteria))
        rights.append(cv2.cornerSubPix(gr, cr, (5, 5), (-1, -1), criteria))
    if len(objects) < 8:
        raise RuntimeError(f"only {len(objects)} usable board views")
    flags = cv2.CALIB_FIX_K3
    rms_l, k_l, d_l, _, _ = cv2.calibrateCamera(objects, lefts, size, None, None, flags=flags)
    rms_r, k_r, d_r, _, _ = cv2.calibrateCamera(objects, rights, size, None, None, flags=flags)
    rms, k_l, d_l, k_r, d_r, rot, trans, _, _ = cv2.stereoCalibrate(
        objects,
        lefts,
        rights,
        k_l,
        d_l,
        k_r,
        d_r,
        size,
        flags=cv2.CALIB_FIX_INTRINSIC,
        criteria=criteria,
    )
    angle = math.degrees(np.linalg.norm(cv2.Rodrigues(rot)[0]))
    return {
        "views_used": len(objects),
        "rms_px": {"left": rms_l, "right": rms_r, "stereo": rms},
        "left": {
            "fx": k_l[0, 0],
            "fy": k_l[1, 1],
            "cx": k_l[0, 2],
            "cy": k_l[1, 2],
            "distortion": d_l.ravel().tolist(),
        },
        "right": {
            "fx": k_r[0, 0],
            "fy": k_r[1, 1],
            "cx": k_r[0, 2],
            "cy": k_r[1, 2],
            "distortion": d_r.ravel().tolist(),
        },
        "baseline_m": float(np.linalg.norm(trans)),
        "translation_m": trans.ravel().tolist(),
        "relative_rotation_deg": angle,
    }


def verdict(estimate: dict, model: dict) -> dict:
    checks = {}
    for side in ("left", "right"):
        k = model["cameras"][side]
        e = estimate[side]
        checks[f"{side}_fx"] = abs(e["fx"] - k["fx_px"]) / k["fx_px"] <= TOLERANCE["focal_rel"]
        checks[f"{side}_fy"] = abs(e["fy"] - k["fy_px"]) / k["fy_px"] <= TOLERANCE["focal_rel"]
        checks[f"{side}_cx"] = abs(e["cx"] - k["cx_px"]) <= TOLERANCE["principal_px"]
        checks[f"{side}_cy"] = abs(e["cy"] - k["cy_px"]) <= TOLERANCE["principal_px"]
    checks["baseline"] = (
        abs(estimate["baseline_m"] - model["baseline_m"]) / model["baseline_m"]
        <= TOLERANCE["baseline_rel"]
    )
    # The right camera sits +baseline along the left optical x axis.
    checks["baseline_direction"] = (
        estimate["translation_m"][0] < 0
    )  # OpenCV T maps left→right points
    checks["relative_rotation"] = estimate["relative_rotation_deg"] <= TOLERANCE["rotation_deg"]
    checks = {k: bool(v) for k, v in checks.items()}
    return {"passed": all(checks.values()), "checks": checks, "tolerance": TOLERANCE}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    render = os.environ.get("ARGUS_GZ_RENDER_PLUGIN", "ogre2")
    pairs = capture(args.out, render)
    estimate = calibrate(pairs)
    model = json.loads(CALIBRATION.read_text())
    result = {
        "model": {"cameras": model["cameras"], "baseline_m": model["baseline_m"]},
        "estimate": estimate,
        "renderer": render,
        **verdict(estimate, model),
    }
    (args.out / "calibration-check.json").write_text(json.dumps(result, indent=2, default=float))
    print(
        json.dumps(
            {
                "passed": result["passed"],
                "checks": result["checks"],
                "estimate": {
                    k: estimate[k] for k in ("views_used", "baseline_m", "relative_rotation_deg")
                },
                "left": estimate["left"],
                "rms_px": estimate["rms_px"],
            },
            indent=2,
            default=float,
        )
    )
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
