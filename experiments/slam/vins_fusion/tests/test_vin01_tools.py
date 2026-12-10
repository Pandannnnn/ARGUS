"""M2-VIN01 (#99): tools, analysis and the isolation/no-truth guards (controlled checks)."""

import ast
import json
import re
from pathlib import Path

import vin01
from argus_slam.common import records as rec
from argus_slam.common.geometry import Pose, q_from_yaw
from argus_slam.common.runlog import RunLog
from argus_slam.vins_fusion.normalizer import VinsNormalizer

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[2]
CAL = ROOT / "simulation/models/x500_stereo/calibration.json"
ADAPTER = ROOT / "runtime/ros2_ws/src/argus_slam/argus_slam"
FORBIDDEN = re.compile(r"groundtruth|ground_truth|/world/|/model/|/fmu/|/tf\b|/evaluation|\.ulg")


def test_config_and_wrapper_hash_commands(tmp_path, capsys):
    assert (
        vin01.main(
            [
                "config",
                "--calibration",
                str(CAL),
                "--out",
                str(tmp_path / "c"),
                "--native",
                str(tmp_path / "n"),
            ]
        )
        == 0
    )
    meta = json.loads((tmp_path / "c" / "config.json").read_text())
    assert meta["files"] == ["cam0.yaml", "cam1.yaml", "vins.yaml"]
    assert str(tmp_path / "n") in (tmp_path / "c" / "vins.yaml").read_text()
    capsys.readouterr()
    assert vin01.main(["wrapper-hash"]) == 0
    digest = capsys.readouterr().out.strip()
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    names = [p.name for p in vin01.wrapper_files()]
    assert sum(n.endswith(".patch") for n in names) == 5 and "normalizer.py" in names


def test_pins_match_the_patches_and_exclude_gps_fusion():
    pins = json.loads((HERE / "pins.json").read_text())
    port = pins["vins_fusion_ros2"]
    assert re.fullmatch(r"[0-9a-f]{40}", port["commit"])
    assert re.fullmatch(r"[0-9a-f]{40}", pins["ceres"]["commit"])
    assert sorted(port["argus_patches"]) == sorted(
        f"patches/{p.name}" for p in (HERE / "patches").glob("*.patch")
    )
    assert "global_fusion" not in port["packages_built"]
    assert "global_fusion" in port["packages_excluded"]
    gps = (HERE / "patches").glob("*.patch")
    assert any("global_fusion/COLCON_IGNORE" in p.read_text() for p in gps)


def test_adapter_and_scripts_use_no_truth_or_flight_inputs():
    """Changing ARGUS geometry with truth to make the pipeline pass is refused by design."""

    sources = [*ADAPTER.rglob("*.py"), *(HERE / "scripts").glob("*.sh"), HERE / "vin01.py"]
    offenders = [
        f"{p.relative_to(ROOT)}:{n}"
        for p in sources
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if FORBIDDEN.search(line) and "_TRUTH_MARKERS" not in line and "FORBIDDEN" not in line
    ]
    assert offenders == []
    run = (HERE / "scripts/run_replay.sh").read_text()
    assert "--ros-domain-id 89" in run and "bin/px4" not in run and "gz sim" not in run


def test_common_code_never_names_an_estimator():
    """Spatial Memory and the common adapter code must not branch on ORB/VINS/Kimera.

    Code tokens (names and string literals that are not docstrings/comments) of the common
    adapter package, the observation contracts and the shared message are checked.
    """

    pattern = re.compile(r"vins|orb_?slam|\borb\b|kimera|loop_fusion", re.IGNORECASE)
    hits = []
    for path in [
        *(ADAPTER / "common").rglob("*.py"),
        ROOT / "packages/contracts/src/argus_contracts/observations.py",
    ]:
        tree = ast.parse(path.read_text())
        docstrings = {  # module/class/function/attribute docstrings: bare string statements
            id(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        }
        for node in ast.walk(tree):
            text = None
            if isinstance(node, ast.Name):
                text = node.id
            elif isinstance(node, ast.Attribute):
                text = node.attr
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = None if id(node) in docstrings else node.value
            if text and pattern.search(text):
                hits.append(f"{path.name}:{getattr(node, 'lineno', '?')}: {text[:40]}")
    msg = ROOT / "runtime/ros2_ws/src/argus_slam_msgs/msg/SlamRecord.msg"
    for n, line in enumerate(msg.read_text().splitlines(), 1):
        code = line.split("#", 1)[0]
        if pattern.search(code):
            hits.append(f"{msg.name}:{n}")
    assert hits == []


def _synthetic_run(tmp_path: Path) -> tuple[Path, Path]:
    run, archive = tmp_path / "run", tmp_path / "archive"
    archive.mkdir()
    (archive / "calibration.json").write_text(CAL.read_text())
    t0 = 21_000_000_000
    with (archive / "index.jsonl").open("w") as f:
        for i in range(40):
            f.write(json.dumps({"stream": "left_image", "stamp_ns": t0 + i * 50_000_000}) + "\n")
    norm = VinsNormalizer(
        rec.RecordFactory("2b0c8c2e-6b55-4c2b-9d3e-0d5f9a3b8c11", "uav-1", "vins-fusion-a"),
        loop_fusion=True,
        child_frame="uav_1/stereo_imu",
        upstream_ref="test",
        config_sha256="sha256:" + "a" * 64,
        wrapper_sha256="sha256:" + "b" * 64,
    )
    history, vio = [], []
    out = norm.declaration(t0)
    for i in range(20):
        t = t0 + i * 100_000_000
        pose = Pose.of((0.5 * i, 0, 5), q_from_yaw(0.0))
        vio.append({"t_ns": t, "p": pose.t, "q": pose.q})
        st = {
            "t_ns": t,
            "solver": "non_linear",
            "track_num": 90,
            "features": 90,
            "process_ms": 10.0,
            "images_in": 2 * i,
            "queued": 0,
            "sync_dropped": 0,
        }
        out += norm.on_status(st, t + 20_000_000)
        out += norm.on_vio(t, pose, [0.0] * 36, t + 20_000_000)
        out += norm.on_rect(t, pose, t + 20_000_000)
    kfs = []
    for idx, i in enumerate((0, 5, 10, 15)):
        p = Pose.of((0.5 * i + 0.05 * idx, 0, 5), q_from_yaw(0.01 * idx))
        kf = {
            "index": idx,
            "sequence": 1,
            "t_ns": t0 + i * 100_000_000,
            "p": list(p.t),
            "q": list(p.q),
            "vio_p": [0.5 * i, 0, 5],
            "vio_q": [0, 0, 0, 1],
            "has_loop": idx == 3,
            "loop_index": 0 if idx == 3 else -1,
        }
        kfs.append(kf)
        history.append({"event": "keyframe", "keyframe": kf})
        out += norm.on_history(history[-1], t0 + 2_000_000_000)
    history.append(
        {
            "event": "loop_detected",
            "cur_index": 3,
            "old_index": 0,
            "cur_t_ns": kfs[3]["t_ns"],
            "old_t_ns": kfs[0]["t_ns"],
        }
    )
    history.append(
        {
            "event": "optimized",
            "revision": 1,
            "cur_index": 3,
            "first_looped_index": 0,
            "cur_t_ns": kfs[3]["t_ns"],
            "solve_ms": 3.0,
            "iterations": 5,
            "yaw_drift_deg": 0.5,
            "keyframes": kfs,
        }
    )
    out += norm.on_history(history[-1], t0 + 2_100_000_000)
    with RunLog(run / "records.jsonl") as log:
        for record_type, record in out:
            log.append(record_type, record)
    (run / "native-history.jsonl").write_text("".join(json.dumps(h) + "\n" for h in history))
    (run / "native-vio.jsonl").write_text("".join(json.dumps(v) + "\n" for v in vio))
    return run, archive


def test_analysis_of_a_synthetic_run(tmp_path, capsys):
    run, archive = _synthetic_run(tmp_path)
    assert vin01.main(["analyze", str(run), "--archive", str(archive)]) == 0
    report = json.loads((run / "analysis.json").read_text())
    assert report["contract"]["invalid"] == 0
    assert report["admission"]["admitted"]
    assert report["coverage"]["images_with_pose_sample"] == 20
    assert report["coverage"]["images_in_a_complete_revision"] == 20
    assert report["revisions"][0]["native"] == 4 and report["revisions"][0]["reconstructed"] == 16
    assert report["reconstruction"]["recomputed_reconstructions"] == 16
    assert report["reconstruction"]["recompute_max_deviation_m"] < 1e-9
    assert report["reconstruction"]["leave_one_out"]["1"]["pairs"] == 3
    assert report["covariance"]["declared"] == "unavailable"
    assert "ADMITTED" in capsys.readouterr().out
