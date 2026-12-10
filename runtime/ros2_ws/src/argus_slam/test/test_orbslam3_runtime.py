"""The ORB-SLAM3 adapter's runtime identity (#97): hashes of what it actually loaded."""

import hashlib
import json
from pathlib import Path

from argus_slam.orbslam3 import node
from argus_slam.orbslam3.normalizer import CAPABILITIES, PIPELINE

ROOT = Path(__file__).resolve().parents[5]
CALIBRATION = ROOT / "simulation/models/x500_stereo/calibration.json"
PINS = ROOT / "experiments/slam/orbslam3/pins.json"


def sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def params(tmp_path, **changes):
    settings = tmp_path / "settings.yaml"
    settings.write_text("%YAML:1.0\nCamera.type: PinHole\n")
    return {
        "uav_id": "uav-1",
        "estimator_instance_id": "orbslam3-a",
        "upstream_ref": "UZ-SLAMLab/ORB_SLAM3@4452a3c4ab75+5 ARGUS patches (tree f83934d12f3c)",
        "config_sha256": sha256(settings),
        "wrapper_sha256": "sha256:" + "1" * 64,
        "calibration": str(CALIBRATION),
        "init_reference_topic": "/uav_1/fmu/out/vehicle_local_position_v1",
        "settings": str(settings),
        "pins": str(PINS),
        "native_tree": "f83934d12f3c9c269540a53e0779b22f8e66b723",
    } | changes


def test_identity_hashes_the_files_the_adapter_and_node_loaded(tmp_path):
    p = params(tmp_path)
    identity = node.runtime_identity(p, instance_id="i-1")
    calibration = json.loads(CALIBRATION.read_text())
    assert identity["schema"] == node.RUNTIME_SCHEMA
    assert identity["pipeline"] == PIPELINE
    assert identity["settings_sha256"] == sha256(Path(p["settings"])) == p["config_sha256"]
    assert identity["calibration_sha256"] == sha256(CALIBRATION)
    assert identity["pins_sha256"] == sha256(PINS)
    assert (identity["rig_id"], identity["rig_sha256"]) == (
        calibration["rig_id"],
        calibration["rig_sha256"],
    )
    assert identity["capabilities"] == CAPABILITIES
    assert identity["capabilities"]["historical_corrections"] == "native"
    assert identity["correction_batches"] == "both"
    assert identity["init_reference_topic"] == p["init_reference_topic"]
    assert identity["native_tree"] == p["native_tree"]


def test_a_changed_settings_file_changes_the_reported_hash(tmp_path):
    p = params(tmp_path)
    before = node.runtime_identity(p, instance_id="i-1")["settings_sha256"]
    Path(p["settings"]).write_text("%YAML:1.0\nORBextractor.nFeatures: 1500\n")
    assert node.runtime_identity(p, instance_id="i-1")["settings_sha256"] != before


def test_unset_files_are_reported_empty_not_guessed(tmp_path):
    identity = node.runtime_identity(
        params(tmp_path, settings="", pins="", calibration="", init_reference_topic=""),
        instance_id="i-1",
    )
    assert identity["settings_sha256"] == identity["pins_sha256"] == ""
    assert identity["calibration_sha256"] == identity["rig_sha256"] == ""
    assert identity["init_reference_topic"] == ""


def test_liveness_reports_native_output_age():
    assert node.liveness(0, None, 50.0) == {"native_lines": 0, "native_age_s": None}
    assert node.liveness(42, 48.5, 50.0) == {"native_lines": 42, "native_age_s": 1.5}
