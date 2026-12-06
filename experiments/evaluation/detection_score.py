#!/usr/bin/env python3
"""Score detector runs against manually checked reference labels (M2-DET01, #87). Offline only.

The reference labels are a small set of development-scene images whose person boxes and
visibility a person checked by hand, chosen before any tuning. They are evaluation data:
the detector never reads them, and no simulator answer key is used to make them.

Usage::

    python3 experiments/evaluation/detection_score.py \\
        --labels data/detection/reference/labels.jsonl \\
        --out data/detection/reference/score-<config_id> data/runs/det01-*/

Labels file: one JSON object per reference image::

    {"image_id": "uav-1/left_camera_optical/12500000000",
     "image_sha256": "sha256:...",          # the run's frames/<t>.png, so the evidence matches
     "view": "usable",                      # or "unusable" (e.g. only sky/water, motion blur)
     "persons": [{"box": {"x_px": 1, "y_px": 2, "width_px": 9, "height_px": 20},
                  "visibility": "full"}],   # "full" or "partial" (occluded, cut off)
     "note": ""}

An image with ``"persons": []`` is a checked empty view. Matching is greedy by descending
confidence at an IoU threshold; reported per condition group (the run's ``--condition``
labels), person size (box height) and visibility, with every miss and false positive listed.
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

SIZE_BINS = ((0, 20, "<20 px"), (20, 40, "20-40 px"), (40, 80, "40-80 px"), (80, 1e9, ">=80 px"))
SWEEP = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7)


def iou(a: dict, b: dict) -> float:
    ax1, ay1 = a["x_px"] + a["width_px"], a["y_px"] + a["height_px"]
    bx1, by1 = b["x_px"] + b["width_px"], b["y_px"] + b["height_px"]
    w = min(ax1, bx1) - max(a["x_px"], b["x_px"])
    h = min(ay1, by1) - max(a["y_px"], b["y_px"])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / (a["width_px"] * a["height_px"] + b["width_px"] * b["height_px"] - inter)


def size_bin(box: dict) -> str:
    return next(name for low, high, name in SIZE_BINS if low <= box["height_px"] < high)


def match(predictions: list[dict], persons: list[dict], iou_min: float):
    """Greedy: each prediction, by descending confidence, takes its best unmatched person."""

    taken: set[int] = set()
    false_positives = []
    for pred in sorted(predictions, key=lambda p: -p["confidence"]):
        best, best_iou = None, iou_min
        for index, person in enumerate(persons):
            if index in taken:
                continue
            overlap = iou(pred["box"], person["box"])
            if overlap >= best_iou:
                best, best_iou = index, overlap
        if best is None:
            false_positives.append(pred)
        else:
            taken.add(best)
    misses = [person for index, person in enumerate(persons) if index not in taken]
    return len(taken), misses, false_positives


def load_runs(run_dirs: list[Path]) -> dict[str, dict]:
    """image SHA-256 -> the processed record, its run's condition labels and run folder.

    Keyed by the image hash, not the image ID: separate captures restart simulation time, so the
    same image ID (camera frame + capture time) recurs across runs of different conditions."""

    images = {}
    for run in run_dirs:
        manifest = json.loads((run / "run.json").read_text())
        for line in (run / "detections.jsonl").read_text().splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            if record["status"] != "processed":
                continue
            images[record["image"]["sha256"]] = {
                "record": record,
                "conditions": manifest.get("conditions", {}),
                "config_id": record["config_id"],
                "run": str(run),
            }
    return images


def condition_key(conditions: dict) -> str:
    return " ".join(f"{k}={conditions[k]}" for k in sorted(conditions)) or "unlabelled"


def predictions_at(record: dict, threshold: float | None) -> list[dict]:
    regions = record["regions"]
    if threshold is None:
        chosen = [r for r in regions if r["candidate"]]
    else:
        chosen = [r for r in regions if r["detection"]["confidence"] >= threshold]
    return [
        {"box": r["detection"]["box"], "confidence": r["detection"]["confidence"]} for r in chosen
    ]


def score(images: dict, labels: list[dict], iou_min: float, threshold: float | None) -> dict:
    groups: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    by_size: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    by_visibility: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    misses, false_positives, problems = [], [], []
    config_ids = set()
    for label in labels:
        found = images.get(label["image_sha256"])
        if found is None:
            problems.append(f"{label['image_id']}: no processed record with this image in the runs")
            continue
        record = found["record"]
        if record["image_id"] != label["image_id"]:
            problems.append(f"{label['image_id']}: the run has this image as {record['image_id']}")
            continue
        config_ids.add(found["config_id"])
        group = groups[condition_key(found["conditions"])]
        group["images"] += 1
        if label["view"] == "unusable":
            group["unusable_views"] += 1
            continue
        persons = label["persons"]
        predictions = predictions_at(record, threshold)
        matched, missed, extra = match(predictions, persons, iou_min)
        group["persons"] += len(persons)
        group["matched"] += matched
        group["misses"] += len(missed)
        group["false_positives"] += len(extra)
        if not persons:
            group["empty_views"] += 1
            group["empty_views_with_candidates"] += bool(extra)
        missed_ids = {id(person) for person in missed}
        for person in persons:
            hit = id(person) not in missed_ids
            for table, key in (
                (by_size, size_bin(person["box"])),
                (by_visibility, person["visibility"]),
            ):
                table[key]["persons"] += 1
                table[key]["matched"] += hit
        misses += [{"image_id": label["image_id"], **person} for person in missed]
        false_positives += [{"image_id": label["image_id"], **pred} for pred in extra]
    for table in (groups, by_size, by_visibility):
        for row in table.values():
            if row.get("persons"):
                row["recall"] = round(row["matched"] / row["persons"], 3)
            predicted = row.get("matched", 0) + row.get("false_positives", 0)
            if "false_positives" in row and predicted:
                row["precision"] = round(row["matched"] / predicted, 3)
    return {
        "iou_min": iou_min,
        "threshold": "per-record candidate flag" if threshold is None else threshold,
        "config_ids": sorted(config_ids),
        "groups": {k: dict(v) for k, v in sorted(groups.items())},
        "by_person_size": {k: dict(v) for k, v in by_size.items()},
        "by_visibility": {k: dict(v) for k, v in by_visibility.items()},
        "misses": misses,
        "false_positives": false_positives,
        "problems": problems,
    }


def sweep(images: dict, labels: list[dict], iou_min: float) -> list[dict]:
    """Recall and false positives over thresholds, from the retained (above-floor) regions."""

    rows = []
    for threshold in SWEEP:
        result = score(images, labels, iou_min, threshold)
        totals = defaultdict(int)
        for group in result["groups"].values():
            for key in ("persons", "matched", "false_positives", "empty_views_with_candidates"):
                totals[key] += group.get(key, 0)
        rows.append(
            {
                "threshold": threshold,
                **totals,
                "recall": round(totals["matched"] / totals["persons"], 3)
                if totals["persons"]
                else None,
            }
        )
    return rows


def markdown(result: dict, rows: list[dict]) -> str:
    lines = [
        f"IoU ≥ {result['iou_min']}, threshold: {result['threshold']}, "
        f"configs: {', '.join(result['config_ids']) or 'none'}",
        "",
        "| Condition | Images | Unusable | Persons | Matched | Misses | FP | Empty views (with FP) "
        "| Recall | Precision |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, g in result["groups"].items():
        lines.append(
            f"| {name} | {g.get('images', 0)} | {g.get('unusable_views', 0)} | "
            f"{g.get('persons', 0)} | {g.get('matched', 0)} | {g.get('misses', 0)} | "
            f"{g.get('false_positives', 0)} | {g.get('empty_views', 0)} "
            f"({g.get('empty_views_with_candidates', 0)}) | {g.get('recall', '-')} | "
            f"{g.get('precision', '-')} |"
        )
    for title, table in (("Person size", "by_person_size"), ("Visibility", "by_visibility")):
        lines += ["", f"| {title} | Persons | Matched | Recall |", "|---|---|---|---|"]
        for name, row in sorted(result[table].items()):
            lines.append(
                f"| {name} | {row['persons']} | {row['matched']} | {row.get('recall', '-')} |"
            )
    lines += ["", "| Threshold | Persons | Matched | Recall | FP | Empty views with FP |"]
    lines.append("|---|---|---|---|---|---|")
    for row in rows:
        lines.append(
            f"| {row['threshold']} | {row['persons']} | {row['matched']} | {row['recall']} | "
            f"{row['false_positives']} | {row['empty_views_with_candidates']} |"
        )
    if result["problems"]:
        lines += ["", "Problems:", *[f"- {p}" for p in result["problems"]]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("runs", nargs="+", type=Path, help="detector run folders")
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--iou", type=float, default=0.5)
    parser.add_argument("--threshold", type=float, help="override the runs' candidate flags")
    args = parser.parse_args(argv)
    labels = [json.loads(line) for line in args.labels.read_text().splitlines() if line.strip()]
    images = load_runs(args.runs)
    result = score(images, labels, args.iou, args.threshold)
    rows = sweep(images, labels, args.iou)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "score.json").write_text(json.dumps({**result, "sweep": rows}, indent=2) + "\n")
    (args.out / "score.md").write_text(markdown(result, rows))
    print(markdown(result, rows))
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
