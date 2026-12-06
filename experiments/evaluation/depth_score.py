#!/usr/bin/env python3
"""Score the common stereo-depth procedure on the #87 development frame sets (M2-DPT01, #88).

Offline, evaluator-only. Run with the workspace environment (it needs NumPy and imports the
online procedure to re-judge reference boxes on the stored disparity; the procedure never
imports this)::

    uv run --frozen python experiments/evaluation/depth_score.py \\
        --out data/depth/score-<config_id> data/runs/dpt01-*/ \\
        [--labels data/detection/reference/labels.jsonl] [--sweep]

For each depth run (``argus-depth bag`` on a frame set) it rebuilds the camera pose of every
capture from the frame set's commanded fixed poses, ray-casts the rendered world's own
primitives and bounds each person with an evaluator envelope (``depth_reference.py``). It
reports, by condition group:

- **matcher accuracy on analytic surfaces**: the disparity error on every pixel whose exact
  depth is known (no person in front), in pixels and as depth error;
- **region coverage**: detector candidate regions matched to a person envelope (by box
  overlap) and false-positive regions, each resolved or unresolved by reason;
- **supported-point error** for resolved person regions: the selected pixel's estimate against
  the visible part of its ray inside the person envelope. Inside it, the error is 0 to the
  envelope's visible depth span (a bound); outside it, the distance to it. Whether the
  estimate is closer to the background surface behind the envelope than to the envelope is
  reported as background capture;
- **height kept**: each resolved estimate's world height against the person's support height
  and the flood-water level, and the horizontal offset to the actor support point (a separate
  reference: the support point is not a visible surface);
- with ``--labels``: the same for the owner-checked reference boxes, judged by the frozen rule
  on the same stored disparity (separates the depth rule from detector misses);
- with ``--sweep``: the sampling rule's coverage and errors under alternative parameter
  values on the identical stored disparity (development tuning only).

The sealed evaluation layout is refused.
"""

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import depth_reference as ref  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "simulation" / "scenes" / "assets.json"
SEALED = ("flood-eval", "flood_eval")
WATER_LEVEL_KEY = "water_level_m"
MATCH_MIN_COVER = 0.5
"""A region is a person's when at least this share of its box lies in the person's projected
envelope box (largest share wins)."""
SURFACE_ERROR_PX = (0.25, 0.5, 1.0)
DEPTH_BINS = ((0, 15), (15, 25), (25, 35), (35, 300))
SURFACE_STRIDE = 4
"""Analytic-surface accuracy is measured on every 4th pixel in both directions (CPU budget)."""


def refuse_sealed(values) -> None:
    for value in values:
        if any(mark in str(value).lower() for mark in SEALED):
            raise SystemExit(f"refused: {value!r} names the sealed evaluation layout")


def box_cover(box: dict, other: dict) -> float:
    """Share of ``box`` inside ``other``."""

    w = min(box["x_px"] + box["width_px"], other["x_px"] + other["width_px"]) - max(
        box["x_px"], other["x_px"]
    )
    h = min(box["y_px"] + box["height_px"], other["y_px"] + other["height_px"]) - max(
        box["y_px"], other["y_px"]
    )
    return max(w, 0) * max(h, 0) / (box["width_px"] * box["height_px"])


def stats(values) -> dict | None:
    values = sorted(v for v in values if v is not None and math.isfinite(v))
    if not values:
        return None

    def pct(p):
        return values[min(len(values) - 1, round(p * (len(values) - 1)))]

    return {
        "n": len(values),
        "p50": round(pct(0.5), 3),
        "p90": round(pct(0.9), 3),
        "max": round(values[-1], 3),
    }


class FrameSet:
    """The evaluator's view of one #87 frame set: poses, world, envelopes and water level."""

    def __init__(self, frames_dir: Path, scenes_root: Path, truth_root: Path, calibration: dict):
        refuse_sealed([frames_dir])
        self.capture = json.loads((frames_dir / "capture.json").read_text())
        self.poses = json.loads((frames_dir / "poses.json").read_text())
        scene, variant = self.capture["scene"], self.capture["variant"]
        refuse_sealed([scene])
        world = scenes_root / scene / variant / f"{self.capture['world']}.sdf"
        digest = "sha256:" + __import__("hashlib").sha256(world.read_bytes()).hexdigest()
        if digest != self.capture["world_sha256"]:
            raise SystemExit(f"{world}: not the world this frame set rendered")
        self.prims = ref.load_world_primitives(world)
        self.envelopes = ref.load_envelopes(truth_root / scene / variant / "targets.json", ASSETS)
        config = json.loads((ROOT / "simulation" / "scenes" / f"{scene}.json").read_text())
        self.water_level_m = config[WATER_LEVEL_KEY]
        self.calibration = calibration
        self.intrinsics = calibration["cameras"]["left"]
        self._cache: dict[int, tuple] = {}

    def pose_at(self, capture_ns: int) -> tuple:
        if capture_ns not in self._cache:
            pose = next(
                (p for p in self.poses if p["sim_start_ns"] - 1 <= capture_ns <= p["sim_end_ns"]),
                None,
            )
            if pose is None:
                raise ValueError(f"capture {capture_ns} is outside every fixed-pose clip")
            self._cache[capture_ns] = ref.camera_pose(pose, self.calibration)
        return self._cache[capture_ns]

    def rays(self, capture_ns: int, us, vs):
        r_wc, t_wc = self.pose_at(capture_ns)
        dirs_cam = ref.pixel_directions(us, vs, self.intrinsics)
        return t_wc, dirs_cam @ r_wc.T, dirs_cam

    def match(self, capture_ns: int, box: dict):
        r_wc, t_wc = self.pose_at(capture_ns)
        best, best_cover = None, MATCH_MIN_COVER
        for env in self.envelopes:
            ebox = ref.envelope_box(env, r_wc, t_wc, self.intrinsics)
            if ebox is None:
                continue
            cover = box_cover(box, ebox)
            if cover >= best_cover:
                best, best_cover = env, cover
        return best

    def background_depth(self, capture_ns: int, us, vs) -> np.ndarray:
        origin, dirs, _ = self.rays(capture_ns, us, vs)
        t, _ = ref.raycast(self.prims, origin, dirs)
        return t

    def person_mask(self, capture_ns: int, us, vs, background: np.ndarray) -> np.ndarray:
        origin, dirs, _ = self.rays(capture_ns, us, vs)
        mask = np.zeros(np.shape(background), bool)
        for env in self.envelopes:
            t_in, _ = env.interval(origin, dirs)
            mask |= t_in < background
        return mask


def surface_accuracy(fs: FrameSet, capture_ns: int, disparity: np.ndarray, fb: float) -> dict:
    """Matcher disparity error on pixels whose exact depth is known (no person in front)."""

    vs, us = np.mgrid[
        0 : disparity.shape[0] : SURFACE_STRIDE, 0 : disparity.shape[1] : SURFACE_STRIDE
    ]
    disparity = disparity[::SURFACE_STRIDE, ::SURFACE_STRIDE]
    background = fs.background_depth(capture_ns, us, vs)
    known = np.isfinite(background) & ~fs.person_mask(capture_ns, us, vs, background)
    truth = fb / background
    valid = known & np.isfinite(disparity) & (disparity > 0)
    err = np.abs(disparity - truth)[valid]
    depth_err = np.abs(fb / disparity[valid] - background[valid])
    return {
        "known_pixels": int(known.sum()),
        "valid_fraction": float(valid.sum() / max(known.sum(), 1)),
        "abs_err_px": err,
        "abs_depth_err_m": depth_err,
        "rel_depth_err": depth_err / background[valid],
    }


def judge_point(fs: FrameSet, capture_ns: int, env, sample: dict) -> dict:
    """Score one resolved supported sample against its person envelope (bounds)."""

    cand = sample["candidate"]
    u, v, z = cand["u_px"], cand["v_px"], sample["depth_m"]
    origin, dirs, dcam = fs.rays(capture_ns, np.array([u]), np.array([v]))
    scale = float(np.linalg.norm(dcam[0]))  # metres along the ray per metre of optical depth
    t_in, t_out = (float(a[0]) for a in env.interval(origin, dirs))
    t_bg = float(fs.background_depth(capture_ns, np.array([u]), np.array([v]))[0])
    world = origin + z * dirs[0]
    on_ray = math.isfinite(t_in) and t_in < t_bg
    out = {
        "target_id": env.target_id,
        "asset": env.asset,
        "depth_m": z,
        "background_depth_m": t_bg,
        "pixel_ray_hits_person_envelope": on_ray,
        "height_above_support_m": float(world[2] - env.support[2]),
        "height_above_water_m": float(world[2] - fs.water_level_m),
        "horizontal_to_support_m": float(np.hypot(*(world[:2] - env.support[:2]))),
    }
    if on_ray:
        lo, hi = t_in, min(t_out, t_bg)
        out["envelope_visible_depth_m"] = (lo, hi)
        if lo <= z <= hi:
            out["error_lower_m"] = 0.0
            out["error_upper_m"] = max(z - lo, hi - z) * scale
        else:
            near = lo if z < lo else hi
            out["error_lower_m"] = abs(z - near) * scale
            out["error_upper_m"] = max(abs(z - lo), abs(z - hi)) * scale
        to_person = out["error_lower_m"]
    else:
        # The selected pixel's ray misses the person: the sample cannot be on the person.
        to_person = math.inf
    to_background = abs(z - t_bg) * scale if math.isfinite(t_bg) else math.inf
    out["captured_by_background"] = bool(to_background < to_person)
    return out


def load_disparity(run_dir: Path, frame: dict, min_disparity: int):
    from argus_depth import disparity as disp

    return disp.to_float(
        disp.decode((run_dir / frame["disparity"]["path"]).read_bytes()), min_disparity
    )


def score(args) -> dict:
    from argus_contracts.observations import PixelBox
    from argus_depth.calibration import load_calibration
    from argus_depth.config import load_config
    from argus_depth.sampling import select_sample

    calibration_raw = json.loads(args.calibration.read_text())
    calibration = load_calibration(args.calibration)
    fb = calibration.fx_baseline
    labels = defaultdict(list)
    if args.labels:
        for line in args.labels.read_text().splitlines():
            if line.strip():
                label = json.loads(line)
                if label.get("view") == "usable":
                    labels[(label["condition"], label["image_id"])].append(label)

    groups: dict[str, dict] = {}
    sweep_inputs = []
    config = None
    for run_dir in args.runs:
        run_dir = Path(run_dir)
        refuse_sealed([run_dir])
        manifest = json.loads((run_dir / "run.json").read_text())
        source = manifest.get("source", {})
        if source.get("kind") != "bag":
            raise SystemExit(
                f"{run_dir}: not an argus-depth bag run of a frame set "
                f"(source {source.get('kind')!r}); only those can be scored"
            )
        run_config = load_config(manifest["config_path"])
        if run_config.sha256 != manifest["config_sha256"]:
            raise SystemExit(f"{run_dir}: its config file changed since the run")
        if config is None:
            config = run_config
        elif config.sha256 != run_config.sha256:
            raise SystemExit("all scored runs must use one depth configuration")
        frames_dir = Path(source["bag"]).parent
        group = frames_dir.name
        fs = FrameSet(frames_dir, args.scenes_root, args.truth_root, calibration_raw)
        frames = {
            f["capture_time_ns"]: f
            for f in map(json.loads, (run_dir / "frames.jsonl").read_text().splitlines())
            if f["status"] == "processed"
        }
        g = groups.setdefault(
            group,
            {
                "surface": defaultdict(list),
                "regions": Counter(),
                "points": [],
                "labels": Counter(),
                "label_points": [],
                "unresolved": [],
            },
        )
        # Matcher accuracy on analytic surfaces, every captured frame.
        for capture, frame in sorted(frames.items()):
            acc = surface_accuracy(fs, capture, load_disparity(run_dir, frame, 0), fb)
            g["surface"]["valid_fraction"].append(acc["valid_fraction"])
            for key in ("abs_err_px", "abs_depth_err_m", "rel_depth_err"):
                g["surface"][key].append(acc[key])
        # Detector candidate regions.
        for record in map(json.loads, (run_dir / "depth.jsonl").read_text().splitlines()):
            env = fs.match(record["capture_time_ns"], record["detection"]["box"])
            kind = "person" if env is not None else "false_positive"
            sample = record["sample"]
            g["regions"][(kind, sample["status"], sample["reason"])] += 1
            if sample["status"] == "resolved" and env is not None:
                g["points"].append(judge_point(fs, record["capture_time_ns"], env, sample))
            elif sample["status"] == "unresolved":
                g["unresolved"].append(
                    {
                        "image_id": record["image_id"],
                        "box": record["detection"]["box"],
                        "matched": kind,
                        "reason": sample["reason"],
                    }
                )
        # Owner-checked reference boxes on the same stored disparity.
        for (condition, image_id), entries in labels.items():
            if condition != group:
                continue
            capture = int(image_id.rsplit("/", 1)[1])
            if capture not in frames:
                continue
            disparity = load_disparity(run_dir, frames[capture], config.sgbm.min_disparity)
            for person in entries[0]["persons"]:
                env = fs.match(capture, person["box"])
                sweep_inputs.append((fs, capture, disparity, person, env, group))
                sample = select_sample(
                    disparity, PixelBox(**person["box"]), calibration, config.sampling
                ).model_dump(mode="json")
                g["labels"][(person["visibility"], sample["status"], sample["reason"])] += 1
                if env is None:
                    g["labels"][("no_envelope_match", "-", None)] += 1
                elif sample["status"] == "resolved":
                    g["label_points"].append(
                        judge_point(fs, capture, env, sample) | {"visibility": person["visibility"]}
                    )

    report = {"config_id": config.config_id, "config_sha256": config.sha256, "groups": {}}
    totals = {"points": [], "label_points": [], "regions": Counter(), "labels": Counter()}
    for group, g in sorted(groups.items()):
        surface = {
            "valid_fraction_mean": round(float(np.mean(g["surface"]["valid_fraction"])), 3),
            "abs_err_px": stats(np.concatenate(g["surface"]["abs_err_px"]).tolist()),
            "abs_depth_err_m": stats(np.concatenate(g["surface"]["abs_depth_err_m"]).tolist()),
            "rel_depth_err": stats(np.concatenate(g["surface"]["rel_depth_err"]).tolist()),
            "share_err_over_px": {
                str(t): round(float(np.mean(np.concatenate(g["surface"]["abs_err_px"]) > t)), 3)
                for t in SURFACE_ERROR_PX
            },
        }
        report["groups"][group] = {
            "surface": surface,
            "regions": summarize_regions(g["regions"]),
            "points": summarize_points(g["points"]),
            "labels": summarize_labels(g["labels"]),
            "label_points": summarize_points(g["label_points"]),
        }
        totals["points"] += g["points"]
        totals["label_points"] += g["label_points"]
        totals["regions"] += g["regions"]
        totals["labels"] += g["labels"]
    report["all"] = {
        "regions": summarize_regions(totals["regions"]),
        "points": summarize_points(totals["points"]),
        "labels": summarize_labels(totals["labels"]),
        "label_points": summarize_points(totals["label_points"]),
    }
    report["points"] = totals["points"]
    report["label_points"] = totals["label_points"]
    report["unresolved_regions"] = [
        u | {"group": k} for k, g in groups.items() for u in g["unresolved"]
    ]
    if args.sweep:
        report["sweep"] = sweep(sweep_inputs, calibration, config)
    return report


def summarize_regions(counter: Counter) -> dict:
    out = {}
    for kind in ("person", "false_positive"):
        rows = {k: v for k, v in counter.items() if k[0] == kind}
        total = sum(rows.values())
        resolved = sum(v for k, v in rows.items() if k[1] == "resolved")
        out[kind] = {
            "regions": total,
            "resolved": resolved,
            "coverage": round(resolved / total, 3) if total else None,
            "unresolved": {k[2]: v for k, v in sorted(rows.items(), key=str) if k[1] != "resolved"},
        }
    return out


def summarize_labels(counter: Counter) -> dict:
    total = sum(v for k, v in counter.items() if k[0] != "no_envelope_match")
    resolved = sum(v for k, v in counter.items() if k[1] == "resolved")
    by_vis = defaultdict(lambda: [0, 0])
    for (vis, status, _), v in counter.items():
        if vis == "no_envelope_match":
            continue
        by_vis[vis][1] += v
        by_vis[vis][0] += v if status == "resolved" else 0
    return {
        "boxes": total,
        "resolved": resolved,
        "coverage": round(resolved / total, 3) if total else None,
        "by_visibility": {k: {"resolved": a, "boxes": b} for k, (a, b) in sorted(by_vis.items())},
        "unresolved": dict(Counter({k[2]: v for k, v in counter.items() if k[1] == "unresolved"})),
        "no_envelope_match": counter.get(("no_envelope_match", "-", None), 0),
    }


def summarize_points(points: list[dict]) -> dict:
    if not points:
        return {"n": 0}
    on = [p for p in points if p["pixel_ray_hits_person_envelope"]]
    return {
        "n": len(points),
        "pixel_ray_hits_person_envelope": len(on),
        "captured_by_background": sum(p["captured_by_background"] for p in points),
        "error_lower_m": stats([p["error_lower_m"] for p in on]),
        "error_upper_m": stats([p["error_upper_m"] for p in on]),
        "within_envelope": sum(p["error_lower_m"] == 0 for p in on),
        "height_above_support_m": stats([p["height_above_support_m"] for p in points]),
        "abs_height_above_support_m": stats([abs(p["height_above_support_m"]) for p in points]),
        "height_above_water_m": stats([p["height_above_water_m"] for p in points]),
        "horizontal_to_support_m": stats([p["horizontal_to_support_m"] for p in points]),
        "near_water_plane": sum(abs(p["height_above_water_m"]) < 0.5 for p in points),
        "by_depth": {
            f"{lo}-{hi} m": {
                "n": len(sel),
                "error_lower_m": stats([p["error_lower_m"] for p in sel if "error_lower_m" in p]),
                "captured_by_background": sum(p["captured_by_background"] for p in sel),
            }
            for lo, hi in DEPTH_BINS
            if (sel := [p for p in points if lo <= p["depth_m"] < hi])
        },
    }


SWEEP = {
    "core_width_fraction": (0.33, 0.5, 0.75),
    "core_height_fraction": (0.33, 0.5, 0.75),
    "surface_depth_m": (0.3, 0.6, 1.0),
    "noise_floor_px": (0.125, 0.25, 0.5),
    "min_mode_fraction": (0.5, 0.6, 0.75),
    "max_nearer_fraction": (0.1, 0.2, 0.35),
    "min_valid_fraction": (0.3, 0.5, 0.75),
    "min_disparity_px": (1.0, 2.0, 2.25, 2.3, 2.5, 3.0),
}


def sweep(inputs, calibration, config) -> dict:
    """One parameter at a time around the configured rule, on the owner-checked boxes."""

    from argus_contracts.observations import PixelBox
    from argus_depth.sampling import select_sample

    out = {}
    for name, values in SWEEP.items():
        rows = []
        for value in values:
            rule = config.sampling.model_copy(update={name: value})
            points, resolved, total = [], 0, 0
            for fs, capture, disparity, person, env, _ in inputs:
                if env is None:
                    continue
                total += 1
                sample = select_sample(disparity, PixelBox(**person["box"]), calibration, rule)
                if sample.status == "resolved":
                    resolved += 1
                    points.append(judge_point(fs, capture, env, sample.model_dump(mode="json")))
            summary = summarize_points(points)
            rows.append(
                {
                    "value": value,
                    "coverage": round(resolved / total, 3) if total else None,
                    "resolved": resolved,
                    "boxes": total,
                    "captured_by_background": summary.get("captured_by_background"),
                    "error_lower_p50_m": (summary.get("error_lower_m") or {}).get("p50"),
                    "error_lower_p90_m": (summary.get("error_lower_m") or {}).get("p90"),
                    "abs_height_above_support_p90_m": (
                        summary.get("abs_height_above_support_m") or {}
                    ).get("p90"),
                }
            )
        out[name] = rows
    return out


def markdown(report: dict) -> str:
    lines = [f"# Depth score: `{report['config_id']}`", ""]
    lines += [
        "## Matcher on analytic surfaces (pixels with exact depth)",
        "",
        "| Group | valid | |Δd| p50 / p90 px | |ΔZ| p50 / p90 m | rel. p50 / p90 | share |Δd| > 0.5 / 1 px |",
        "|---|---|---|---|---|---|",
    ]
    for group, g in report["groups"].items():
        s = g["surface"]
        lines.append(
            f"| {group} | {s['valid_fraction_mean']:.2f} | {s['abs_err_px']['p50']} / "
            f"{s['abs_err_px']['p90']} | {s['abs_depth_err_m']['p50']} / "
            f"{s['abs_depth_err_m']['p90']} | {s['rel_depth_err']['p50']} / "
            f"{s['rel_depth_err']['p90']} | {s['share_err_over_px']['0.5']} / "
            f"{s['share_err_over_px']['1.0']} |"
        )
    for title, key, pkey in (
        ("Detector candidate regions", "regions", "points"),
        ("Owner-checked reference boxes", "labels", "label_points"),
    ):
        lines += ["", f"## {title}", ""]
        lines += [
            "| Group | person regions resolved | unresolved reasons | false-positive regions resolved "
            "| ray hits envelope | background capture | error lower p50 / p90 m | upper p50 / p90 m "
            "| |height − support| p50 / p90 m | near water plane |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for group, g in list(report["groups"].items()) + [("**all**", report["all"])]:
            pts = g[pkey]
            if key == "regions":
                person, fp = g["regions"]["person"], g["regions"]["false_positive"]
                cov = f"{person['resolved']}/{person['regions']}"
                reasons = ", ".join(f"{k} {v}" for k, v in person["unresolved"].items()) or "-"
                fpcov = f"{fp['resolved']}/{fp['regions']}"
            else:
                lab = g["labels"]
                cov = f"{lab['resolved']}/{lab['boxes']}"
                reasons = ", ".join(f"{k} {v}" for k, v in lab["unresolved"].items()) or "-"
                fpcov = "-"
            if pts.get("n"):
                el, eu = pts["error_lower_m"] or {}, pts["error_upper_m"] or {}
                hs = pts["abs_height_above_support_m"]
                lines.append(
                    f"| {group} | {cov} | {reasons} | {fpcov} | "
                    f"{pts['pixel_ray_hits_person_envelope']}/{pts['n']} | "
                    f"{pts['captured_by_background']} | {el.get('p50')} / {el.get('p90')} | "
                    f"{eu.get('p50')} / {eu.get('p90')} | {hs['p50']} / {hs['p90']} | "
                    f"{pts['near_water_plane']} |"
                )
            else:
                lines.append(f"| {group} | {cov} | {reasons} | {fpcov} | - | - | - | - | - | - |")
    if "sweep" in report:
        lines += ["", "## Sampling sweep (owner-checked boxes, one parameter at a time)", ""]
        lines += [
            "| Parameter | value | coverage | background capture | error lower p50 / p90 m "
            "| |height − support| p90 m |",
            "|---|---|---|---|---|---|",
        ]
        for name, rows in report["sweep"].items():
            for row in rows:
                lines.append(
                    f"| {name} | {row['value']} | {row['resolved']}/{row['boxes']} | "
                    f"{row['captured_by_background']} | {row['error_lower_p50_m']} / "
                    f"{row['error_lower_p90_m']} | {row['abs_height_above_support_p90_m']} |"
                )
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("runs", nargs="+", type=Path, help="argus-depth bag run folders")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels", type=Path, help="owner-checked reference labels (jsonl)")
    parser.add_argument("--scenes-root", type=Path, default=ROOT / "data" / "scenes")
    parser.add_argument("--truth-root", type=Path, default=ROOT / "data" / "evaluation" / "scenes")
    parser.add_argument(
        "--calibration",
        type=Path,
        default=ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json",
    )
    parser.add_argument("--sweep", action="store_true", help="tune the sampling rule (dev only)")
    args = parser.parse_args(argv)
    refuse_sealed([args.out, *args.runs])
    report = score(args)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "score.json").write_text(json.dumps(report, indent=2, default=float) + "\n")
    (args.out / "score.md").write_text(markdown(report))
    print(markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
