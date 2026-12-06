"""The evaluator-only depth references and scorer (#88), on hand-made geometry."""

import importlib.util
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
ref = importlib.import_module("depth_reference")
SPEC = importlib.util.spec_from_file_location("depth_score", HERE / "depth_score.py")
score = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(score)

CALIBRATION = json.loads(
    (ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json").read_text()
)
K = CALIBRATION["cameras"]["left"]
WORLD = """<sdf version="1.9"><world name="w">
<model name="ground_plane"><static>true</static><link name="link">
  <visual name="visual"><geometry><plane><normal>0 0 1</normal><size>9 9</size></plane></geometry></visual>
</link></model>
<model name="house"><static>true</static><pose>20 0 0 0 0 0.3</pose><link name="link">
  <visual name="roof"><pose>0 0 4.1 0 0 0</pose><geometry><box><size>6 6 0.2</size></box></geometry></visual>
</link></model>
<include><name>person_00</name><uri>x</uri><pose>20 0 4.2 0 0 0</pose></include>
</world></sdf>"""


@pytest.fixture
def world(tmp_path):
    path = tmp_path / "w.sdf"
    path.write_text(WORLD)
    return ref.load_world_primitives(path)


def test_the_world_primitives_exclude_included_people(world):
    assert [p.name for p in world] == ["ground_plane/visual", "house/roof"]
    roof = world[1]
    assert roof.kind == "box" and roof.centre == pytest.approx([20, 0, 4.1])
    assert roof.yaw == pytest.approx(0.3)


def test_a_rotated_visual_is_refused(tmp_path):
    path = tmp_path / "w.sdf"
    path.write_text(WORLD.replace("<pose>0 0 4.1 0 0 0</pose>", "<pose>0 0 4.1 0.1 0 0</pose>"))
    with pytest.raises(ValueError):
        ref.load_world_primitives(path)


def test_the_camera_pose_looks_forward_and_45_degrees_down():
    r_wc, t_wc = ref.camera_pose({"xyz": [0, 0, 12], "yaw_rad": 0.0}, CALIBRATION)
    assert t_wc == pytest.approx([0.19, 0.125, 12.24 - 0.045], abs=1e-6)
    assert r_wc[:, 2] == pytest.approx([math.sqrt(0.5), 0, -math.sqrt(0.5)], abs=1e-6)
    r_wc, _ = ref.camera_pose({"xyz": [0, 0, 12], "yaw_rad": math.pi / 2}, CALIBRATION)
    assert r_wc[:, 2] == pytest.approx([0, math.sqrt(0.5), -math.sqrt(0.5)], abs=1e-6)


def test_ray_casting_gives_exact_optical_depths(world):
    r_wc, t_wc = ref.camera_pose({"xyz": [0, 0, 12], "yaw_rad": 0.0}, CALIBRATION)
    # The principal ray meets the ground (z 0) after 12.195 / sin 45° of travel.
    dirs = ref.pixel_directions(np.array([320.0]), np.array([240.0]), K) @ r_wc.T
    t, index = ref.raycast(world, t_wc, dirs)
    assert world[index[0]].name == "ground_plane/visual"
    assert t[0] == pytest.approx(12.195 / math.sqrt(0.5) * 1.0, rel=1e-6)
    # A pixel aimed at the roof's top surface (4.2 m) gets the roof's exact depth.
    u, v, z = ref.project(np.array([[20.0, 0.0, 4.2]]), r_wc, t_wc, K)
    dirs = ref.pixel_directions(u, v, K) @ r_wc.T
    t, index = ref.raycast(world, t_wc, dirs)
    assert world[index[0]].name == "house/roof" and t[0] == pytest.approx(z[0], rel=1e-6)


def test_the_envelope_interval_brackets_the_person(tmp_path):
    truth = tmp_path / "t.json"
    truth.write_text(
        json.dumps(
            {
                "targets": [
                    {
                        "target_id": "target_00",
                        "asset": "standing_person",
                        "position_m": {"east_m": 0.0, "north_m": 0.0, "up_m": 4.0},
                        "yaw_rad": 0.0,
                        "height_m": 1.8,
                    }
                ]
            }
        )
    )
    (env,) = ref.load_envelopes(truth, ROOT / "simulation" / "scenes" / "assets.json")
    origin = np.array([0.0, 0.0, 20.0])
    t_in, t_out = env.interval(origin, np.array([[0.0, 0.0, -1.0]]))
    assert t_in[0] == pytest.approx(20 - 5.9) and t_out[0] == pytest.approx(16.0)
    t_in, _ = env.interval(origin, np.array([[1.0, 0.0, -1.0]]))  # misses it
    assert math.isinf(t_in[0])


class FakeFrameSet(score.FrameSet):
    def __init__(self, prims, envelopes):
        self.prims, self.envelopes = prims, envelopes
        self.calibration, self.intrinsics = CALIBRATION, K
        self.water_level_m = 0.6
        self._cache = {0: ref.camera_pose({"xyz": [0, 0, 12], "yaw_rad": 0.0}, CALIBRATION)}


def test_a_point_on_the_person_scores_inside_and_a_background_point_is_flagged(world, tmp_path):
    env = ref.Envelope(
        "target_00", "standing_person", np.array([20.0, 0, 4.2]), np.array([20.0, 0]), 0.4, 6.1
    )
    fs = FakeFrameSet(world, [env])
    r_wc, t_wc = fs.pose_at(0)
    u, v, _ = ref.project(np.array([[20.0, 0.0, 5.0]]), r_wc, t_wc, K)
    u, v = round(float(u[0])), round(float(v[0]))
    dirs = ref.pixel_directions(np.array([u]), np.array([v]), K) @ r_wc.T
    t_in, t_out = env.interval(t_wc, dirs)
    inside = {"candidate": {"u_px": u, "v_px": v}, "depth_m": float((t_in[0] + t_out[0]) / 2)}
    result = score.judge_point(fs, 0, env, inside)
    assert result["pixel_ray_hits_person_envelope"] and result["error_lower_m"] == 0.0
    assert not result["captured_by_background"]
    assert 0.0 < result["height_above_support_m"] < 1.9
    background = float(fs.background_depth(0, np.array([u]), np.array([v]))[0])
    behind = {"candidate": {"u_px": u, "v_px": v}, "depth_m": background}
    result = score.judge_point(fs, 0, env, behind)
    assert result["captured_by_background"] and result["error_lower_m"] > 0


def test_matching_uses_box_overlap_with_the_projected_envelope(world):
    env = ref.Envelope(
        "target_00", "standing_person", np.array([20.0, 0, 4.2]), np.array([20.0, 0]), 0.4, 6.1
    )
    fs = FakeFrameSet(world, [env])
    r_wc, t_wc = fs.pose_at(0)
    ebox = ref.envelope_box(env, r_wc, t_wc, K)
    inner = {
        "x_px": ebox["x_px"] + 1,
        "y_px": ebox["y_px"] + 1,
        "width_px": ebox["width_px"] / 2,
        "height_px": ebox["height_px"] / 2,
    }
    assert fs.match(0, inner) is env
    far = inner | {"x_px": ebox["x_px"] + 200}
    assert fs.match(0, far) is None


def test_the_sealed_layout_is_refused():
    with pytest.raises(SystemExit):
        score.refuse_sealed(["data/runs/dpt01-flood-eval-a-baseline-h12"])


def test_a_live_run_is_refused_with_a_reason(tmp_path):
    run = tmp_path / "dpt01-live-1-stereo"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({"source": {"kind": "ros_topic"}}))
    with pytest.raises(SystemExit, match="not an argus-depth bag run"):
        score.main([str(run), "--out", str(tmp_path / "score")])
