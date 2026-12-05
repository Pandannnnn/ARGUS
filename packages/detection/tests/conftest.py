"""Controlled fixtures: the committed config and a stub model. No weights, torch or ROS."""

import json
from pathlib import Path

import numpy as np
import pytest
from argus_detection.config import WEIGHT_FILES, DetectorConfig, file_sha256, load_config
from argus_detection.postprocess import RawPrediction

ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = ROOT / "config" / "detection" / "rtdetr-r18vd-pilot-v1.json"
PROCESSOR = {
    "image_processor_type": "RTDetrImageProcessor",
    "do_resize": True,
    "size": {"height": 640, "width": 640},
    "resample": 2,
    "do_rescale": True,
    "rescale_factor": 0.00392156862745098,
    "do_normalize": False,
    "do_pad": False,
}


@pytest.fixture
def processor_config() -> dict:
    """The upstream preprocessor_config.json values that matter to the box mapping."""

    return dict(PROCESSOR)


@pytest.fixture
def config() -> DetectorConfig:
    return load_config(CONFIG_PATH)


@pytest.fixture
def fake_weights(tmp_path, config) -> tuple[Path, DetectorConfig]:
    """A weights folder of placeholder files, and the config re-pinned to them."""

    folder = tmp_path / "weights"
    folder.mkdir()
    for name in WEIGHT_FILES:
        content = json.dumps(PROCESSOR) if name == "preprocessor_config.json" else name
        (folder / name).write_text(content)
    files = {name: file_sha256(folder / name) for name in WEIGHT_FILES}
    pinned = config.model_copy(update={"model": config.model.model_copy(update={"files": files})})
    return folder, pinned


class StubModel:
    """Returns fixed queries: (score, cx, cy, w, h) rows, the same for every image."""

    def __init__(self, rows=((0.9, 0.5, 0.5, 0.1, 0.2),), fail: Exception | None = None):
        self.rows = np.array(rows, dtype=np.float64).reshape(-1, 5)
        self.fail = fail
        self.calls = 0

    def predict(self, rgb: np.ndarray) -> RawPrediction:
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return RawPrediction(
            person_scores=self.rows[:, 0],
            boxes_cxcywh=self.rows[:, 1:],
            preprocess_ms=1.0,
            inference_ms=5.0,
        )

    def describe(self) -> dict:
        return {"adapter": "StubModel"}


@pytest.fixture
def stub() -> type[StubModel]:
    return StubModel
