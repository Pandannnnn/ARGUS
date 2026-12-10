"""Crop/context pairs: one candidate crop and the wider view from the same capture (Q14).

A pair is built from one detector :class:`~argus_detection.records.FrameRecord` region and the
exact frame PNG it was detected on (checked against its SHA-256):

- **crop**: a square window centred on the candidate box, ``scale`` × its longer side and at
  least ``min_side_px``, shifted to lie inside the frame, resized to ``out_px``;
- **context**: a copy of the whole frame with the crop window outlined, padded to a square
  (keeping the aspect ratio) and resized to ``out_px``.

Both images arrive at the processor's tile size, so it neither splits nor distorts them. The
pair keeps its source run, frame artifact, candidate ID, detector box and the crop window in
source pixels. Nothing here holds poses, world coordinates or evaluator truth.

:func:`build_review_pairs` selects the development review set by a fixed rule from the owner-
checked reference frames of #87: per frame, the highest-confidence candidate that matches a
reference person (IoU ≥ 0.5) and the highest-confidence candidate that overlaps no reference
person (IoU < 0.1). Those labels only choose which crops are reviewed; the model never sees
them, and the owner's review decides what each crop shows. :func:`build_pilot_pairs`
selects frames outside the reference set for prompt and runtime pilots.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest, UavId
from argus_contracts.observations import ArtifactRef, Detection, FrameName, PixelBox
from argus_detection.records import FrameRecord, Region
from PIL import Image, ImageDraw
from pydantic import UUID4, Field, FiniteFloat

from argus_vlm.config import ImagesSpec, file_sha256

PAIR_KIND = "argus.vlm-pair"
SEALED = ("flood-eval", "flood_eval")
"""The sealed evaluation layout: never rendered, inspected or tuned on (#83, #87)."""
MATCH_IOU = 0.5
"""The detection scorer's match threshold (#87)."""
BACKGROUND_IOU = 0.1
"""Below this overlap with every reference person, a candidate is a background candidate.

Candidates in between are mostly loose second boxes on a person already found, so neither
rule takes them."""


class SealedLayout(ValueError):
    pass


def refuse_sealed(values: list[str]) -> None:
    for value in values:
        if any(mark in str(value).lower() for mark in SEALED):
            raise SealedLayout(f"refused: {value!r} names the sealed evaluation layout")


def pair_id(image_sha256: str, candidate_id: uuid.UUID, images_sha256: str) -> uuid.UUID:
    """Deterministic and a valid UUID4, as ``SemanticAnnotation.capture_id`` requires."""

    digest = hashlib.sha256(f"{image_sha256}|{candidate_id}|{images_sha256}".encode()).digest()
    return uuid.UUID(bytes=digest[:16], version=4)


class ReviewHint(ContractModel):
    """Why a pair is in the review set, from the owner-checked boxes. Never model input."""

    rule: Literal["matched", "background"]
    best_iou: FiniteFloat = Field(ge=0, le=1)
    person_height_px: FiniteFloat | None = Field(default=None, gt=0)
    visibility: Literal["full", "partial"] | None = None


class PairRecord(ContractModel):
    schema_version: SchemaVersion
    kind: Literal["argus.vlm-pair"]
    pair_id: UUID4
    image_id: Annotated[str, Field(min_length=1, max_length=200)]
    uav_id: UavId
    camera_frame: FrameName
    capture_time_ns: int = Field(ge=0)
    source_run: Annotated[str, Field(min_length=1, max_length=500)]
    source_image: ArtifactRef
    """The detector run's frame, relative to ``source_run``."""
    candidate_id: uuid.UUID
    candidate_rank: int = Field(ge=0)
    detection: Detection
    crop_box: PixelBox
    """The crop window in source-image pixels (also the outline in the context image)."""
    crop: ArtifactRef
    context: ArtifactRef
    """Both relative to the folder holding the pair records."""
    images_sha256: Sha256Digest
    """The images section of the config the pair was built with."""
    condition: dict[str, str]
    selection: Literal["review", "pilot", "live"]
    hint: ReviewHint | None = None


def crop_window(box: PixelBox, images: ImagesSpec) -> PixelBox:
    """The square crop window in source pixels, inside the frame."""

    spec = images.crop
    width, height = images.source_width_px, images.source_height_px
    side = max(spec.min_side_px, round(spec.scale * max(box.width_px, box.height_px)))
    side = min(side, width, height)
    cx = box.x_px + box.width_px / 2
    cy = box.y_px + box.height_px / 2
    x = min(max(round(cx - side / 2), 0), width - side)
    y = min(max(round(cy - side / 2), 0), height - side)
    return PixelBox(x_px=x, y_px=y, width_px=side, height_px=side)


def make_images(rgb: np.ndarray, window: PixelBox, images: ImagesSpec) -> tuple[Image.Image, ...]:
    """``(crop, context)`` as the model receives them."""

    height, width = rgb.shape[:2]
    if (width, height) != (images.source_width_px, images.source_height_px):
        raise ValueError(
            f"expected a {images.source_width_px}x{images.source_height_px} frame, "
            f"got {width}x{height}"
        )
    frame = Image.fromarray(rgb, "RGB")
    x, y, side = int(window.x_px), int(window.y_px), int(window.width_px)
    crop = frame.crop((x, y, x + side, y + side)).resize(
        (images.crop.out_px, images.crop.out_px), Image.Resampling.BICUBIC
    )
    ctx = images.context
    marked = frame.copy()
    ImageDraw.Draw(marked).rectangle(
        (x, y, x + side - 1, y + side - 1), outline=ctx.marker_rgb, width=ctx.marker_width_px
    )
    square = max(width, height)
    canvas = Image.new("RGB", (square, square), ctx.letterbox_rgb)
    canvas.paste(marked, ((square - width) // 2, (square - height) // 2))
    context = canvas.resize((ctx.out_px, ctx.out_px), Image.Resampling.BICUBIC)
    return crop, context


def save_png(image: Image.Image, folder: Path, relative: str) -> ArtifactRef:
    path = Path(folder) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")
    return ArtifactRef(path=relative, sha256=file_sha256(path), media_type="image/png")


def load_frame(run_dir: Path, record: FrameRecord) -> np.ndarray:
    """The detector's exact frame, refused if it differs from the recorded hash."""

    if record.image is None:
        raise ValueError(f"{record.image_id}: the record has no image")
    path = Path(run_dir) / record.image.path
    digest = file_sha256(path)
    if digest != record.image.sha256:
        raise ValueError(f"{path}: {digest} does not match the record's {record.image.sha256}")
    return np.asarray(Image.open(path).convert("RGB"))


def make_pair(
    run_dir: Path,
    record: FrameRecord,
    region: Region,
    images: ImagesSpec,
    out_dir: Path,
    condition: dict[str, str],
    selection: Literal["review", "pilot", "live"],
    hint: ReviewHint | None = None,
    rgb: np.ndarray | None = None,
) -> PairRecord:
    rgb = load_frame(run_dir, record) if rgb is None else rgb
    window = crop_window(region.detection.box, images)
    crop, context = make_images(rgb, window, images)
    pid = pair_id(record.image.sha256, region.candidate_id, images.sha256)
    return PairRecord(
        schema_version=1,
        kind=PAIR_KIND,
        pair_id=pid,
        image_id=record.image_id,
        uav_id=record.uav_id,
        camera_frame=record.camera_frame,
        capture_time_ns=record.capture_time_ns,
        source_run=str(run_dir),
        source_image=record.image,
        candidate_id=region.candidate_id,
        candidate_rank=region.rank,
        detection=region.detection,
        crop_box=window,
        crop=save_png(crop, out_dir, f"images/{pid}-crop.png"),
        context=save_png(context, out_dir, f"images/{pid}-context.png"),
        images_sha256=images.sha256,
        condition=condition,
        selection=selection,
        hint=hint,
    )


def iou(a: PixelBox, b: dict) -> float:
    ax1, ay1 = a.x_px + a.width_px, a.y_px + a.height_px
    bx1, by1 = b["x_px"] + b["width_px"], b["y_px"] + b["height_px"]
    w = min(ax1, bx1) - max(a.x_px, b["x_px"])
    h = min(ay1, by1) - max(a.y_px, b["y_px"])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / (a.width_px * a.height_px + b["width_px"] * b["height_px"] - inter)


@dataclass(frozen=True)
class RunFrame:
    run_dir: Path
    record: FrameRecord
    condition: dict[str, str]


def read_records(run_dir: Path) -> list[FrameRecord]:
    lines = (Path(run_dir) / "detections.jsonl").read_text().splitlines()
    return [FrameRecord.model_validate_json(line) for line in lines if line.strip()]


def index_runs(run_dirs: list[Path]) -> dict[str, RunFrame]:
    """Processed frames of the given detector runs, by image SHA-256."""

    refuse_sealed([str(d) for d in run_dirs])
    frames: dict[str, RunFrame] = {}
    for run_dir in sorted(Path(d) for d in run_dirs):
        manifest = json.loads((run_dir / "run.json").read_text())
        condition = {k: str(v) for k, v in manifest.get("conditions", {}).items()}
        refuse_sealed(list(condition.values()))
        for record in read_records(run_dir):
            if record.status == "processed" and record.image is not None:
                frames.setdefault(record.image.sha256, RunFrame(run_dir, record, condition))
    return frames


def _candidates(record: FrameRecord) -> list[Region]:
    return [region for region in record.regions if region.candidate]


def build_review_pairs(
    labels_path: Path, run_dirs: list[Path], images: ImagesSpec, out_dir: Path
) -> list[PairRecord]:
    """Per reference frame: the top matched and the top background candidate."""

    refuse_sealed([str(labels_path), str(out_dir)])
    frames = index_runs(run_dirs)
    pairs = []
    for line in Path(labels_path).read_text().splitlines():
        if not line.strip():
            continue
        label = json.loads(line)
        if label.get("checked_by") != "owner":
            raise ValueError(f"{label['image_id']}: the reference frame is not owner-checked")
        found = frames.get(label["image_sha256"])
        if found is None:
            raise ValueError(f"{label['image_id']}: no detector run holds this exact image")
        persons = label["persons"]
        chosen: dict[str, tuple[Region, ReviewHint]] = {}
        for region in _candidates(found.record):
            scores = [iou(region.detection.box, p["box"]) for p in persons]
            best = max(scores, default=0.0)
            if best >= MATCH_IOU:
                rule = "matched"
            elif best < BACKGROUND_IOU:
                rule = "background"
            else:
                continue
            if rule in chosen:
                continue
            person = persons[scores.index(best)] if best > 0 else None
            chosen[rule] = (
                region,
                ReviewHint(
                    rule=rule,
                    best_iou=round(best, 4),
                    person_height_px=person["box"]["height_px"] if person else None,
                    visibility=person.get("visibility") if person else None,
                ),
            )
        rgb = load_frame(found.run_dir, found.record) if chosen else None
        for rule in ("matched", "background"):
            if rule in chosen:
                region, hint = chosen[rule]
                pairs.append(
                    make_pair(
                        found.run_dir,
                        found.record,
                        region,
                        images,
                        out_dir,
                        found.condition,
                        "review",
                        hint,
                        rgb,
                    )
                )
    return pairs


def build_pilot_pairs(
    run_dirs: list[Path],
    images: ImagesSpec,
    out_dir: Path,
    exclude_labels: Path | None,
    frame_index: int,
) -> list[PairRecord]:
    """Per run: the top candidate of the ``frame_index``-th processed frame by capture time,
    skipping reference frames, so pilots never touch the review set."""

    refuse_sealed([str(d) for d in run_dirs] + [str(out_dir)])
    excluded = set()
    if exclude_labels is not None:
        for line in Path(exclude_labels).read_text().splitlines():
            if line.strip():
                excluded.add(json.loads(line)["image_sha256"])
    pairs = []
    for run_dir in sorted(Path(d) for d in run_dirs):
        manifest = json.loads((run_dir / "run.json").read_text())
        condition = {k: str(v) for k, v in manifest.get("conditions", {}).items()}
        refuse_sealed(list(condition.values()))
        usable = sorted(
            (
                r
                for r in read_records(run_dir)
                if r.status == "processed"
                and r.image is not None
                and r.image.sha256 not in excluded
                and _candidates(r)
            ),
            key=lambda r: r.capture_time_ns,
        )
        if frame_index < len(usable):
            record = usable[frame_index]
            region = _candidates(record)[0]
            pairs.append(make_pair(run_dir, record, region, images, out_dir, condition, "pilot"))
    return pairs


def write_pairs(pairs: list[PairRecord], out_dir: Path) -> Path:
    path = Path(out_dir) / "pairs.jsonl"
    if path.exists():
        raise FileExistsError(f"{path} exists; pair sets are never overwritten")
    path.write_text("".join(p.model_dump_json() + "\n" for p in pairs))
    return path


def read_pairs(folder: Path) -> list[PairRecord]:
    lines = (Path(folder) / "pairs.jsonl").read_text().splitlines()
    return [PairRecord.model_validate_json(line) for line in lines if line.strip()]


def open_pair(folder: Path, pair: PairRecord) -> tuple[Image.Image, Image.Image]:
    """The pair's crop and context, refused if either file changed."""

    loaded = []
    for ref in (pair.crop, pair.context):
        path = Path(folder) / ref.path
        digest = file_sha256(path)
        if digest != ref.sha256:
            raise ValueError(f"{path}: {digest} does not match the pair's {ref.sha256}")
        loaded.append(Image.open(path).convert("RGB"))
    return loaded[0], loaded[1]
