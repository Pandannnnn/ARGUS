"""The real OpenCV matcher on a synthetic stereo pair, the run folders and the live pairing.

The pair is built from exact disparities, so the matcher's result can be checked. No ROS:
the bag and live sources are exercised through their pure parts.
"""

import json
import struct
import uuid
from pathlib import Path

import numpy as np
import pytest
from argus_contracts.metadata import EventMetadata
from argus_contracts.observations import Observation, PixelBox
from argus_depth import disparity as disp
from argus_depth.config import DepthConfig
from argus_depth.pipeline import StereoPair, StereoRun, judge_run, load_jsonl
from argus_depth.records import DepthRegionRecord, StereoFrameRecord
from argus_depth.sampling import select_sample
from argus_depth.sources import StereoPairer, cdr_stamp
from argus_detection.config import load_config as load_detector_config
from argus_detection.pipeline import Frame as DetectorFrame
from argus_detection.pipeline import FrameProcessor, RunWriter
from argus_detection.postprocess import RawPrediction
from argus_detection.records import SourceRef
from argus_detection.selection import Selected

ROOT = Path(__file__).resolve().parents[3]
DETECTOR_CONFIG = ROOT / "config" / "detection" / "rtdetr-r18vd-pilot-v2.json"
H, W = 480, 640
PERSON = (300, 200, 20, 40)  # x, y, w, h in the left image
BACKGROUND_D, PERSON_D = 4.0, 8.0  # 20 m and 10 m


def texture(rng, height, width) -> np.ndarray:
    """Smoothed random texture the matcher can lock onto."""

    import cv2

    noise = rng.integers(0, 256, (height, width, 3), dtype=np.uint8)
    return cv2.GaussianBlur(noise, (3, 3), 0)


def synthetic_pair(seed: int = 0, person=PERSON) -> tuple[np.ndarray, np.ndarray]:
    """A background surface at 4 px and a person block at 8 px, with exact shifts.

    A left pixel ``u`` at disparity ``d`` appears at ``u - d`` in the right image.
    """

    rng = np.random.default_rng(seed)
    margin = 16
    back = texture(rng, H, W + margin)
    left = back[:, :W].copy()
    right = back[:, int(BACKGROUND_D) : W + int(BACKGROUND_D)].copy()
    x, y, w, h = person
    patch = texture(rng, h, w)
    left[y : y + h, x : x + w] = patch
    d = int(PERSON_D)
    right[y : y + h, x - d : x - d + w] = patch
    return left, right


def test_the_matcher_recovers_exact_synthetic_disparities(calibration, config):
    left, right = synthetic_pair()
    raw = disp.StereoMatcher(config).compute(left, right)
    assert raw.dtype == np.int16
    d = disp.to_float(raw, config.sgbm.min_disparity)
    assert np.nanmedian(d[50:150, 100:600]) == pytest.approx(BACKGROUND_D, abs=0.1)
    x, y, w, h = PERSON
    assert np.nanmedian(d[y + 5 : y + h - 5, x + 5 : x + w - 5]) == pytest.approx(PERSON_D, abs=0.1)
    # The left band the search cannot reach is invalid, never a fabricated zero.
    assert np.isnan(d[:, : config.sgbm.num_disparities - 1]).all()
    sample = select_sample(
        d, PixelBox(x_px=x, y_px=y, width_px=w, height_px=h), calibration, config.sampling
    )
    assert sample.status == "resolved"
    assert sample.depth_m == pytest.approx(10.0, abs=0.15)
    # The disparity artifact round-trips losslessly.
    assert np.array_equal(disp.decode(disp.encode(raw)), raw)


def test_v2_padding_searches_the_left_band(calibration, config, config_v2):
    """v1 leaves the first 47 columns invalid; v2's left padding lets them match (#147)."""

    left, right = synthetic_pair(person=(12, 200, 20, 40))
    v1 = disp.to_float(disp.StereoMatcher(config).compute(left, right))
    raw = disp.StereoMatcher(config_v2).compute(left, right)
    assert raw.dtype == np.int16 and raw.shape == (H, W) and raw.flags.c_contiguous
    v2 = disp.to_float(raw)
    band = slice(8, config.sgbm.max_disparity_px)
    assert np.isnan(v1[50:150, band]).all()
    assert np.nanmedian(v2[50:150, band]) == pytest.approx(BACKGROUND_D, abs=0.1)
    assert np.isfinite(v2[50:150, band]).mean() > 0.9
    # Away from the band both configurations see the same scene.
    assert np.nanmedian(np.abs(v2 - v1)[50:150, 100:600]) < 0.1
    box = PixelBox(x_px=12, y_px=200, width_px=20, height_px=40)
    assert select_sample(v1, box, calibration, config.sampling).status == "unresolved"
    sample = select_sample(v2, box, calibration, config_v2.sampling)
    assert sample.status == "resolved"
    assert sample.depth_m == pytest.approx(10.0, abs=0.15)


def test_the_matcher_refuses_a_wrongly_sized_pair(config):
    left, right = synthetic_pair()
    with pytest.raises(ValueError):
        disp.StereoMatcher(config).compute(left, right[:, :-1])


V1_SHA256 = "sha256:475e67343f201960e0916ee5d47f1bbd4f49c495145c07da68de5fd49d994310"


@pytest.mark.parametrize("name", ["config", "config_v2"])
def test_the_committed_configurations(request, name):
    config = request.getfixturevalue(name)
    assert len(config.method_version) <= 100
    assert config.sha256 == DepthConfig.model_validate(config.model_dump()).sha256
    detector = load_detector_config(DETECTOR_CONFIG)
    assert config.selection == type(config.selection).model_validate(
        detector.selection.model_dump()
    ), "depth and detection select the same captures"


def test_v1_stays_pinned_and_v2_is_the_default(config, config_v2):
    from argus_depth.cli import DEFAULT_CONFIG

    assert config.config_id == "sgbm-pilot-v1" and config.sha256 == V1_SHA256
    assert config.method_version == "supported-core-mode/v1/sgbm-pilot-v1"
    assert config.sgbm.left_padding_px is None and config.sampling.ceiling_disparity_px is None
    assert config_v2.config_id == "sgbm-pilot-v2"
    assert config_v2.method_version == "supported-core-mode/v2/sgbm-pilot-v2"
    assert config_v2.sgbm.left_padding_px == 48
    assert config_v2.sampling.ceiling_disparity_px == config_v2.sgbm.max_disparity_px == 47
    # Apart from the padding, the rule id and the ceiling, v2 is v1.
    same = {"config_id", "status"}
    v1, v2 = config.model_dump(exclude=same), config_v2.model_dump(exclude=same)
    del v2["sgbm"]["left_padding_px"], v2["sampling"]["ceiling_disparity_px"]
    v2["sampling"]["rule"] = "supported-core-mode/v1"
    assert v1 == v2
    assert DEFAULT_CONFIG.name == "sgbm-pilot-v2.json"


@pytest.mark.parametrize(
    ("section", "change"),
    [
        ("sgbm", {"num_disparities": 40}),
        ("sgbm", {"block_size": 4}),
        ("sgbm", {"p2": 10}),
        ("sampling", {"min_valid_fraction": 0}),
        ("sgbm", {"left_padding_px": 0}),
        ("sampling", {"ceiling_disparity_px": 47}),  # v1 has no ceiling guard
        ("sampling", {"rule": "supported-core-mode/v2"}),  # v2 needs one
        ("sampling", {"rule": "supported-core-mode/v2", "ceiling_disparity_px": 48}),
        ("sampling", {"rule": "supported-core-mode/v2", "ceiling_disparity_px": 2}),
    ],
)
def test_invalid_configurations_are_refused(config, section, change):
    data = config.model_dump(mode="json")
    data[section] |= change
    with pytest.raises(ValueError):
        DepthConfig.model_validate(data)


def test_a_config_with_an_unknown_field_is_refused(config):
    data = config.model_dump(mode="json") | {"extra": 1}
    with pytest.raises(ValueError):
        DepthConfig.model_validate(data)


class OnePersonModel:
    """Stands in for the detector: one region at the synthetic person's box."""

    def predict(self, rgb):
        x, y, w, h = PERSON
        row = [(x + w / 2) / W, (y + h / 2) / H, w / W, h / H]
        return RawPrediction(
            person_scores=np.array([0.9]),
            boxes_cxcywh=np.array([row]),
            preprocess_ms=0.0,
            inference_ms=0.0,
        )

    def describe(self):
        return {"adapter": "OnePersonModel"}


def detector_run(tmp_path: Path, frames: list[tuple[int, np.ndarray]]) -> Path:
    config = load_detector_config(DETECTOR_CONFIG)
    out = tmp_path / "det"
    writer = RunWriter(out, config, DETECTOR_CONFIG, {"conditions": {}})
    processor = FrameProcessor(
        config, OnePersonModel(), writer, "uav-1", "uav_1/left_camera_optical"
    )
    for capture, rgb in frames:
        processor.process(
            DetectorFrame(
                rgb, capture, Selected(capture // 500_000_000, 0, ()), SourceRef(kind="bag"), 0
            )
        )
    writer.close({}, {})
    return out


def stereo_run(tmp_path, config, calibration) -> StereoRun:
    return StereoRun(
        tmp_path / "depth",
        config,
        Path("config/depth/sgbm-pilot-v1.json"),
        calibration,
        Path("calibration.json"),
        {"source": {"kind": "test"}, "uav_id": "uav-1"},
    )


def test_a_run_keeps_the_pair_and_disparity_and_judges_the_detector_regions(
    tmp_path, config, calibration
):
    left, right = synthetic_pair()
    det = detector_run(tmp_path, [(1_000_000_000, left), (1_500_000_000, left)])
    run = stereo_run(tmp_path, config, calibration)
    matcher = disp.StereoMatcher(config)
    record = run.process(
        StereoPair(left, right, 1_000_000_000, 0, det / "frames" / "1000000000.png"), matcher
    )
    assert record.status == "processed"
    run.process(StereoPair(left, None, 1_500_000_000, 0), matcher)  # no right image
    run.close({"kind": "test"})
    frames = load_jsonl(run.out_dir / "frames.jsonl", StereoFrameRecord)
    assert [f.status for f in frames] == ["processed", "failed"]
    assert "no right image" in frames[1].reason
    from argus_detection.config import file_sha256

    for artifact in (record.left_image, record.right_image, record.disparity):
        assert file_sha256(run.out_dir / artifact.path) == artifact.sha256

    summary = judge_run(run.out_dir, det, config, calibration)
    assert summary["resolved"] == 1 and summary["unresolved_reasons"] == {"missing_stereo_pair": 1}
    regions = load_jsonl(run.out_dir / "depth.jsonl", DepthRegionRecord)
    resolved, missing = regions
    assert resolved.sample.depth_m == pytest.approx(10.0, abs=0.15)
    assert resolved.depth_evidence.depth_m == resolved.sample.depth_m
    assert resolved.depth_evidence.method_version == "supported-core-mode/v1/sgbm-pilot-v1"
    assert resolved.left_image.sha256 == record.left_image.sha256
    assert resolved.point_body is not None and resolved.point_body.z < 0  # below the UAV
    assert missing.sample.reason == "missing_stereo_pair" and missing.disparity is None
    assert missing.depth_evidence.depth_m is None
    # The region's evidence fits the observation contract unchanged.
    Observation(
        metadata=EventMetadata(
            schema_version=1,
            run_id=uuid.uuid4(),
            producer_id="uav-1/perception",
            event_id=uuid.uuid4(),
            sequence=1,
            simulation_time_ns=resolved.capture_time_ns,
            recorded_at="2026-12-06T00:00:00Z",
        ),
        observation_id=uuid.uuid4(),
        uav_id="uav-1",
        capture_time_ns=resolved.capture_time_ns,
        left_image=resolved.left_image,
        right_image=resolved.right_image,
        image_width_px=W,
        image_height_px=H,
        calibration_sha256=resolved.calibration_sha256,
        camera_frame=resolved.camera_frame,
        detection=resolved.detection,
        depth=resolved.depth_evidence,
        capture_pose=None,
    )
    with pytest.raises(FileExistsError):
        judge_run(run.out_dir, det, config, calibration)


def test_a_stereo_run_of_a_different_left_image_is_refused(tmp_path, config, calibration):
    left, right = synthetic_pair()
    other, _ = synthetic_pair(seed=1)
    det = detector_run(tmp_path, [(1_000_000_000, other)])
    run = stereo_run(tmp_path, config, calibration)
    run.process(StereoPair(left, right, 1_000_000_000, 0), disp.StereoMatcher(config))
    run.close({})
    with pytest.raises(ValueError, match="differs"):
        judge_run(run.out_dir, det, config, calibration)


def test_an_existing_run_is_never_overwritten(tmp_path, config, calibration):
    (tmp_path / "depth").mkdir()
    (tmp_path / "depth" / "run.json").write_text("{}")
    with pytest.raises(FileExistsError):
        stereo_run(tmp_path, config, calibration)


def test_a_run_under_another_configuration_is_not_judged(tmp_path, config, calibration):
    left, right = synthetic_pair()
    det = detector_run(tmp_path, [(1_000_000_000, left)])
    run = stereo_run(tmp_path, config, calibration)
    run.close({})
    other = config.model_copy(update={"config_id": "sgbm-other"})
    with pytest.raises(ValueError, match="another depth configuration"):
        judge_run(run.out_dir, det, other, calibration)
    manifest = json.loads((run.out_dir / "run.json").read_text())
    assert manifest["calibration_sha256"] == calibration.sha256


def cdr(capture_ns: int) -> bytes:
    sec, nanosec = divmod(capture_ns, 1_000_000_000)
    return b"\x00\x01\x00\x00" + struct.pack("<iI", sec, nanosec) + b"frame-id..."


def test_the_stamp_is_read_from_the_serialized_header():
    assert cdr_stamp(cdr(12_345_000_001)) == 12_345_000_001
    with pytest.raises(ValueError):
        cdr_stamp(b"\x00\x00\x00\x00" + b"\x00" * 8)  # big-endian CDR


def test_live_pairing_selects_like_the_detector_and_waits_for_the_right_image():
    pairer = StereoPairer(500_000_000)
    # Left first, then its right: one pair.
    assert pairer.on_left(100_000_000, "L1", 1) == ([], [])
    assert pairer.on_right(100_000_000, "R1") == (100_000_000, "L1", "R1", 1)
    # Same bin: not selected, so its right is just remembered.
    assert pairer.on_left(148_000_000, "Lx", 2) == ([], [])
    assert pairer.on_right(148_000_000, "Rx") is None
    # Right first, then its selected left.
    assert pairer.on_right(552_000_000, "R2") is None
    assert pairer.on_left(552_000_000, "L2", 3) == ([(552_000_000, "L2", "R2", 3)], [])
    # A selected left whose right never comes is given up one period later.
    assert pairer.on_left(1_000_000_000, "L3", 4) == ([], [])
    assert pairer.on_left(1_548_000_000, "L4", 5) == ([], [(1_000_000_000, 4)])
    assert pairer.drain() == [(1_548_000_000, 5)]
    assert pairer.counts["selected"] == 4 and pairer.counts["missing_right"] == 2
