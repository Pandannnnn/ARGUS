"""Draw a run's regions onto copies of its images, for inspection only.

Candidates are drawn in green with their confidence; retained regions below the candidate
threshold in thin yellow. Images without any candidate are annotated too, and the run's
original images and records are never modified.
"""

from pathlib import Path

from PIL import Image, ImageDraw

from argus_detection.records import FrameRecord

CANDIDATE = (40, 220, 40)
BELOW = (240, 210, 0)


def annotate_record(record: FrameRecord, run_dir: Path, out_dir: Path, below: bool) -> Path:
    image = Image.open(Path(run_dir) / record.image.path).convert("RGB")
    draw = ImageDraw.Draw(image)
    for region in reversed(record.regions):
        if not region.candidate and not below:
            continue
        box = region.detection.box
        colour = CANDIDATE if region.candidate else BELOW
        x0, y0 = box.x_px, box.y_px
        draw.rectangle(
            (x0, y0, x0 + box.width_px, y0 + box.height_px),
            outline=colour,
            width=2 if region.candidate else 1,
        )
        if region.candidate:
            draw.text(
                (x0 + 2, max(0.0, y0 - 11)), f"{region.detection.confidence:.2f}", fill=colour
            )
    candidates = sum(1 for region in record.regions if region.candidate)
    draw.text((4, 4), f"{record.image_id}  candidates {candidates}", fill=(255, 255, 255))
    path = Path(out_dir) / f"{record.capture_time_ns}.png"
    image.save(path)
    return path


def annotate_run(records: list[FrameRecord], run_dir: Path, below: bool = False) -> list[Path]:
    out_dir = Path(run_dir) / "annotated"
    out_dir.mkdir(exist_ok=True)
    return [
        annotate_record(record, run_dir, out_dir, below)
        for record in records
        if record.status == "processed" and record.image is not None
    ]
