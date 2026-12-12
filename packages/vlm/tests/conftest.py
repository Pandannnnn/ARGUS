"""Controlled fixtures: committed configs, a stub VLM and detector runs made with #87's own
record writer and a stub detector. No weights, torch or ROS."""

import json
import time
from pathlib import Path

import numpy as np
import pytest
from argus_detection.config import load_config as load_detector_config
from argus_detection.pipeline import Frame, FrameProcessor, RunWriter
from argus_detection.postprocess import RawPrediction
from argus_detection.records import SourceRef
from argus_detection.selection import Selected
from argus_vlm.config import load_config
from argus_vlm.model import Generation

ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = ROOT / "config" / "vlm"
CONFIG_PATH = CONFIG_DIR / "smolvlm-256m-json-v1.json"
DETECTOR_CONFIG = ROOT / "config" / "detection" / "rtdetr-r18vd-pilot-v2.json"
UAV, CAMERA = "uav-1", "uav_1/left_camera_optical"
VALID = (
    ' {"person": "yes", "support": "roof", "landmarks": ["building", "tree"], '
    '"conditions": ["flooding"], "uncertain": [], "description": "A person on a roof."}'
)


@pytest.fixture
def config():
    return load_config(CONFIG_PATH)


class StubVlm:
    """Returns fixed replies in turn; can fail or take time like a real request."""

    def __init__(self, replies=(VALID,), fail: Exception | None = None, delay_s: float = 0.0):
        self.replies = list(replies)
        self.fail = fail
        self.delay_s = delay_s
        self.calls = 0

    def generate(self, crop, context) -> Generation:
        self.calls += 1
        assert crop.size == (512, 512) and context.size == (512, 512)
        if self.delay_s:
            time.sleep(self.delay_s)
        if self.fail is not None:
            raise self.fail
        reply = self.replies[(self.calls - 1) % len(self.replies)]
        return Generation(
            reply=reply,
            generated=reply,
            prompt_tokens=417,
            generated_tokens=40,
            hit_token_limit=False,
            preprocess_ms=1.0,
            generate_ms=5.0,
        )

    def describe(self) -> dict:
        return {"adapter": "StubVlm", "parameters": 1}


@pytest.fixture
def stub_vlm() -> type[StubVlm]:
    return StubVlm


class StubDetector:
    """(score, cx, cy, w, h) rows in normalized image coordinates, the same for every image."""

    def __init__(self, rows):
        self.rows = np.array(rows, dtype=np.float64).reshape(-1, 5)

    def predict(self, rgb):
        return RawPrediction(
            person_scores=self.rows[:, 0],
            boxes_cxcywh=self.rows[:, 1:],
            preprocess_ms=1.0,
            inference_ms=5.0,
        )

    def describe(self) -> dict:
        return {"adapter": "StubDetector"}


def frame_rgb(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 255, (480, 640, 3), dtype=np.uint8)


def detector_run(folder: Path, times_ns, rows, conditions=None, close=True):
    """A real #87 run folder: run.json, frames/*.png and detections.jsonl. ``rows`` are the
    same for every frame, or a function of the capture time giving each frame's own."""

    config = load_detector_config(DETECTOR_CONFIG)
    writer = RunWriter(
        folder,
        config,
        DETECTOR_CONFIG,
        {
            "conditions": conditions or {"layout": "flood-dev-a", "variant": "baseline"},
            "uav_id": UAV,
            "camera_frame": CAMERA,
        },
    )
    processor = FrameProcessor(config, StubDetector([]), writer, UAV, CAMERA)
    records = []
    for t in times_ns:
        processor.model = StubDetector(rows(t) if callable(rows) else rows)
        records.append(
            processor.process(
                Frame(
                    rgb=frame_rgb(t),
                    capture_time_ns=t,
                    selection=Selected(t // 500_000_000, t % 500_000_000, ()),
                    source=SourceRef(kind="bag", topic="/uav_1/stereo/left/image_raw"),
                    received_wall_ns=time.time_ns(),
                )
            )
        )
    if close:
        writer.close({}, {})
    return records


@pytest.fixture
def make_detector_run():
    return detector_run


def box(x, y, w, h):
    return {"x_px": x, "y_px": y, "width_px": w, "height_px": h}


def write_labels(path: Path, frames: list[tuple], checked_by="owner") -> Path:
    """frames: (record, [person boxes]) pairs, in the reference-label format of #87."""

    lines = []
    for record, persons in frames:
        lines.append(
            json.dumps(
                {
                    "image_id": record.image_id,
                    "image_sha256": record.image.sha256,
                    "condition": "flood-dev-a-baseline-h12",
                    "view": "usable",
                    "persons": [{"box": b, "visibility": "full"} for b in persons],
                    "checked_by": checked_by,
                }
            )
        )
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture
def labels():
    return write_labels
