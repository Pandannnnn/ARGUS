"""Turn raw person scores and normalized boxes into regions in source-image pixels.

The model sees the whole source image stretched to its input size, with no crop or padding
(see the config's ``preprocessing``). A normalized model box therefore maps onto the source
image by multiplying by the source width and height; no letterbox offset exists to undo.
"""

import math
from dataclasses import dataclass

import numpy as np
from argus_contracts.observations import Detection, PixelBox

from argus_detection.config import DetectorConfig
from argus_detection.records import Region, candidate_id

DECIMALS = 2
"""Box coordinates are rounded to 1/100 px so records are compact and stable."""


@dataclass(frozen=True)
class RawPrediction:
    """What a model returns for one image: one row per query."""

    person_scores: np.ndarray
    """Shape (Q,), probabilities in [0, 1]."""
    boxes_cxcywh: np.ndarray
    """Shape (Q, 4), normalized centre x, centre y, width, height."""
    preprocess_ms: float = 0.0
    inference_ms: float = 0.0


def to_pixel_box(cxcywh, width: int, height: int) -> PixelBox | None:
    """Map a normalized box to the source image and clip it; None if nothing is left."""

    cx, cy, w, h = (float(v) for v in cxcywh)
    x0 = max(0.0, round((cx - w / 2) * width, DECIMALS))
    y0 = max(0.0, round((cy - h / 2) * height, DECIMALS))
    x1 = min(float(width), round((cx + w / 2) * width, DECIMALS))
    y1 = min(float(height), round((cy + h / 2) * height, DECIMALS))
    box_w = round(x1 - x0, DECIMALS)
    box_h = round(y1 - y0, DECIMALS)
    if box_w <= 0 or box_h <= 0:
        return None
    # Rounding must never push the far edge past the image (Observation checks it strictly).
    while x0 + box_w > width:
        box_w = math.nextafter(box_w, 0.0)
    while y0 + box_h > height:
        box_h = math.nextafter(box_h, 0.0)
    return PixelBox(x_px=x0, y_px=y0, width_px=box_w, height_px=box_h)


def regions_from_raw(
    raw: RawPrediction,
    width: int,
    height: int,
    config: DetectorConfig,
    image_sha256: str,
) -> tuple[tuple[Region, ...], int]:
    """Retained regions by descending confidence, and how many clipped to nothing."""

    scores = np.asarray(raw.person_scores, dtype=np.float64)
    boxes = np.asarray(raw.boxes_cxcywh, dtype=np.float64)
    if scores.ndim != 1 or boxes.shape != (scores.shape[0], 4):
        raise ValueError(
            f"expected (Q,) scores and (Q, 4) boxes, got {scores.shape}, {boxes.shape}"
        )
    if not (np.isfinite(scores).all() and np.isfinite(boxes).all()):
        raise ValueError("the model returned non-finite scores or boxes")
    thresholds = config.thresholds
    order = np.argsort(-scores, kind="stable")
    regions: list[Region] = []
    degenerate = 0
    for query in order:
        score = float(min(max(scores[query], 0.0), 1.0))
        if score < thresholds.record_floor or len(regions) >= thresholds.max_records_per_image:
            break
        box = to_pixel_box(boxes[query], width, height)
        if box is None:
            degenerate += 1
            continue
        regions.append(
            Region(
                candidate_id=candidate_id(image_sha256, config.sha256, int(query)),
                rank=len(regions),
                query_index=int(query),
                candidate=score >= thresholds.candidate,
                detection=Detection(
                    box=box,
                    confidence=score,
                    detector=config.detector_name,
                    detector_version=config.detector_version,
                    preprocessing_sha256=config.preprocessing_sha256,
                ),
                model_box_cxcywh=tuple(float(v) for v in boxes[query]),
            )
        )
    return tuple(regions), degenerate
