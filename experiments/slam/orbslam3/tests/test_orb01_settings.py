"""M3-ORB01 (#90): ORB-SLAM3 settings come from the rig calibration unchanged."""

import copy
import json
from pathlib import Path

import pytest
from argus_orb01 import settings

ROOT = Path(__file__).resolve().parents[4]
CAL_PATH = ROOT / "simulation/models/x500_stereo/calibration.json"
CAL = json.loads(CAL_PATH.read_text())


def test_camera_and_imu_values_come_from_the_calibration():
    s = settings.build(CAL)
    left = CAL["cameras"]["left"]
    assert s["Camera.type"] == "Rectified"
    assert (s["Camera1.fx"], s["Camera1.fy"], s["Camera1.cx"], s["Camera1.cy"]) == (
        left["fx_px"],
        left["fy_px"],
        left["cx_px"],
        left["cy_px"],
    )
    assert s["Stereo.b"] == CAL["baseline_m"]
    assert s["IMU.NoiseGyro"] == CAL["noise"]["gyro_noise_density_rad_s_sqrt_hz"]
    assert s["IMU.NoiseAcc"] == CAL["noise"]["accel_noise_density_m_s2_sqrt_hz"]
    assert s["IMU.Frequency"] == CAL["rates_hz"]["imu"]
    assert s["Camera.fps"] == CAL["rates_hz"]["cameras"]


def test_imu_to_left_camera_is_the_optical_frame_of_the_rig():
    t = settings.build(CAL)["IMU.T_b_c1"]
    # Optical axes in the IMU (FLU) frame: x right = -y, y down = -z, z forward = +x.
    rot = [row[:3] for row in t[:3]]
    assert [[round(v, 9) for v in row] for row in rot] == [[0, 0, 1], [-1, 0, 0], [0, -1, 0]]
    assert [row[3] for row in t[:3]] == [0.0, 0.125, 0.0]


def test_only_tuning_values_can_be_overridden(tmp_path):
    text, meta = settings.render(CAL_PATH, {"ORBextractor.iniThFAST": "10"})
    assert "ORBextractor.iniThFAST: 10" in text
    assert meta["overrides"] == {"ORBextractor.iniThFAST": 10}
    with pytest.raises(ValueError, match="calibration values cannot be overridden"):
        settings.render(CAL_PATH, {"Stereo.b": "0.3"})


def test_unrectified_or_distorted_rigs_are_refused():
    cal = copy.deepcopy(CAL)
    cal["cameras"]["right"]["distortion_model"] = "plumb_bob"
    with pytest.raises(ValueError, match="distorted"):
        settings.build(cal)
    cal = copy.deepcopy(CAL)
    cal["stereo"]["translation_m"]["y"] = 0.01
    with pytest.raises(ValueError, match="not rectified"):
        settings.build(cal)


def test_rendered_yaml_records_its_calibration():
    text, meta = settings.render(CAL_PATH)
    assert text.startswith("%YAML:1.0")
    assert meta["calibration_sha256"] in text
    assert "IMU.fastInit: 1" in text
    assert set(meta["tuning"]) == set(settings.TUNING)
