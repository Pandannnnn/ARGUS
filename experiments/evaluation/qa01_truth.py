#!/usr/bin/env python3
"""Evaluator-only truth check of the M2-QA01 (#101) live run. Report only: no pass marks.

    uv run --frozen python experiments/evaluation/qa01_truth.py \\
        --sightings data/runs/qa01-live-1/sightings.json \\
        --targets data/evaluation/scenes/flood-dev-a/baseline/targets.json \\
        --archive data/replay/qa01-live-1 \\
        --slam data/runs/qa01-live-1/slam --slam data/runs/qa01-replay-1/slam \\
        --out data/runs/qa01-live-1/truth

Two comparisons, after the run, never fed back online:

1. **People.** Each resolved sighting's mission-frame position against the scene's evaluator-only
   person locations (the generator's answer key). The answer key is in the generator's frame:
   Gazebo's world, with the launch pad at its origin. The recording's sealed reference places
   PX4's local origin, which is the mission frame's origin, in that world (``slam_score``'s
   geodetic placement), and every person is shifted by it. Per sighting: the nearest person, the
   horizontal distance, and the height against the person's support point and top. Per person:
   the resolved sightings nearest to it within 1, 2 and 5 m horizontally. The bins are
   reporting conventions, not pass marks. A sighting's position is a point on the visible
   surface the stereo depth found, not the support point, so a person standing on a roof is
   expected up to about their height above the support point.
2. **Trajectory.** Each SLAM run (the live one, and the replay's) against the recording's
   sealed true path, scored by #100's ``slam_score.score_run`` (causal and final ATE, coverage
   and failure periods; never scale). The live run started before the recording; only the
   recording's flight interval is scored.

This module reads only the run's outputs, the answer key and, through ``slam_score``, the
sealed reference after its hash check. Nothing online imports it.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import slam_score  # noqa: E402

LABEL = (
    "EVALUATOR ONLY, report only (M2-QA01, #101): compared after the run, never fed online; "
    "no pass marks."
)
BINS_M = (1.0, 2.0, 5.0)


def targets_in_mission_frame(answer_key: dict, origin_world_enu_m) -> list[dict]:
    """The answer key's people with their support point in the mission frame."""

    ox, oy, oz = (float(v) for v in origin_world_enu_m)
    out = []
    for t in answer_key["targets"]:
        p = t["position_m"]
        if p.get("frame_id") not in (None, "mission_enu"):
            raise ValueError(f"{t['target_id']}: unexpected frame {p.get('frame_id')}")
        out.append(
            {
                "target_id": t["target_id"],
                "on": t.get("on"),
                "asset": t.get("asset"),
                "height_m": float(t.get("height_m") or 0.0),
                "support_m": (p["east_m"] - ox, p["north_m"] - oy, p["up_m"] - oz),
            }
        )
    return out


def compare_people(sightings: list[dict], targets: list[dict]) -> dict:
    """Resolved sightings against the people (horizontal nearest), with per-person bins."""

    resolved = [s for s in sightings if s.get("status") == "resolved" and s.get("position_enu_m")]
    per_sighting = []
    for s in resolved:
        e, n, u = s["position_enu_m"]
        best = min(targets, key=lambda t: math.hypot(e - t["support_m"][0], n - t["support_m"][1]))
        sx, sy, sz = best["support_m"]
        per_sighting.append(
            {
                "observation_id": s.get("observation_id"),
                "capture_time_ns": s.get("capture_time_ns"),
                "position_enu_m": [e, n, u],
                "nearest_target": best["target_id"],
                "horizontal_m": math.hypot(e - sx, n - sy),
                "distance_3d_to_support_m": math.dist((e, n, u), (sx, sy, sz)),
                "above_support_m": u - sz,
                "above_top_m": u - (sz + best["height_m"]),
            }
        )
    per_target = []
    for t in targets:
        mine = [p for p in per_sighting if p["nearest_target"] == t["target_id"]]
        h = sorted(p["horizontal_m"] for p in mine)
        per_target.append(
            {
                "target_id": t["target_id"],
                "on": t["on"],
                "asset": t["asset"],
                "support_m": [round(v, 3) for v in t["support_m"]],
                "height_m": t["height_m"],
                "nearest_resolved_sightings": len(mine),
                **{f"within_{b:g}m": sum(x <= b for x in h) for b in BINS_M},
                "closest_horizontal_m": h[0] if h else None,
                "median_horizontal_m_within_5m": float(np.median([x for x in h if x <= 5.0]))
                if any(x <= 5.0 for x in h)
                else None,
            }
        )
    horizontal = [p["horizontal_m"] for p in per_sighting]
    return {
        "sightings": len(sightings),
        "resolved": len(resolved),
        "unresolved_by_reason": dict(
            Counter(s.get("unresolved_reason") for s in sightings if s.get("status") != "resolved")
        ),
        "resolved_within": {f"{b:g}m": sum(x <= b for x in horizontal) for b in BINS_M},
        "resolved_farther_than_5m_from_every_person": sum(x > 5.0 for x in horizontal),
        "horizontal_m": slam_score.sm.stats(horizontal),
        "above_support_m_within_2m": slam_score.sm.stats(
            [p["above_support_m"] for p in per_sighting if p["horizontal_m"] <= 2.0]
        ),
        "people_with_a_resolved_sighting_within_2m": sum(t["within_2m"] > 0 for t in per_target),
        "people": len(targets),
        "per_target": per_target,
        "per_sighting": per_sighting,
    }


def trajectory(slam_runs: list[Path], archive: Path, truth: dict) -> list[dict]:
    """#100's scorer on each SLAM run against the recording's sealed reference."""

    out = []
    for run in slam_runs:
        refs = slam_score.read_references(run / "init-references.jsonl")
        try:
            doc = slam_score.score_run(run, archive, truth, refs)
        except slam_score.ScoreError as error:
            out.append({"run_dir": str(run), "error": str(error)})
            continue
        c, f = doc["causal"], doc.get("final", {})

        def g(d, *keys):
            for k in keys:
                d = (d or {}).get(k)
            return d

        out.append(
            {
                "run_dir": str(run),
                "flight_s": doc["flight_s"],
                "causal_resolved": c["resolved"],
                "causal_unresolved": c["unresolved"],
                "causal_ate_m": g(c, "ate", "position_m"),
                "causal_coverage": g(c, "coverage", "fraction"),
                "causal_failures_after_startup": g(c, "failures", "after_startup"),
                "final_ate_best_fit_m": g(f, "ate_best_fit", "position_m"),
                "final_ate_latest_alignment_m": g(
                    f, "ate_mission_frame_latest_alignment", "position_m"
                ),
                "final_coverage": g(f, "coverage", "fraction"),
                "alignment": {
                    k: g(doc, "alignment", *k.split("."))
                    for k in ("source", "versions", "aligned_versions", "v1_against_truth")
                },
                "score": doc,
            }
        )
    return out


def markdown(report: dict) -> str:
    p = report["people"]
    lines = [
        "# M2-QA01 truth check (evaluator only, report only)",
        "",
        f"{report['label']}",
        "",
        f"Mission origin in the world: {report['frame']['origin_world_enu_m']} "
        f"({report['frame']['method']})",
        "",
        f"- Sightings {p['sightings']}, resolved {p['resolved']}; unresolved "
        f"{p['unresolved_by_reason']}",
        f"- Resolved within 1 / 2 / 5 m (horizontal) of a person: "
        f"{p['resolved_within']['1m']} / {p['resolved_within']['2m']} / "
        f"{p['resolved_within']['5m']}; farther than 5 m from every person: "
        f"{p['resolved_farther_than_5m_from_every_person']}",
        f"- People with a resolved sighting within 2 m: "
        f"{p['people_with_a_resolved_sighting_within_2m']} of {p['people']}",
        "",
        "| Person | On | Support (E, N, U) m | Nearest sightings | ≤1 m | ≤2 m | ≤5 m | Closest (m) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for t in p["per_target"]:
        closest = (
            f"{t['closest_horizontal_m']:.2f}" if t["closest_horizontal_m"] is not None else ""
        )
        lines.append(
            f"| {t['target_id']} | {t['on']} | {tuple(t['support_m'])} | "
            f"{t['nearest_resolved_sightings']} | {t['within_1m']} | {t['within_2m']} | "
            f"{t['within_5m']} | {closest} |"
        )
    lines += [
        "",
        "| SLAM run | Causal ATE RMSE / p95 (m) | Causal coverage | Final ATE best fit "
        "RMSE (m) | Final ATE, latest alignment RMSE (m) |",
        "|---|---|---|---|---|",
    ]
    for t in report["trajectory"]:
        if "error" in t:
            lines.append(f"| {t['run_dir']} | {t['error']} | | | |")
            continue

        def r(d, k="rmse"):
            return f"{d[k]:.3f}" if d and d.get(k) is not None else "n/a"

        lines.append(
            f"| {Path(t['run_dir']).parent.name}/{Path(t['run_dir']).name} | "
            f"{r(t['causal_ate_m'])} / {r(t['causal_ate_m'], 'p95')} | "
            f"{(t['causal_coverage'] or 0):.3f} | {r(t['final_ate_best_fit_m'])} | "
            f"{r(t['final_ate_latest_alignment_m'])} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sightings", type=Path, required=True, help="qa01.py's sightings.json")
    parser.add_argument("--targets", type=Path, required=True, help="the scene's answer key")
    parser.add_argument("--archive", type=Path, required=True, help="the run's raw recording")
    parser.add_argument("--truth-root", type=Path, help="default: beside the replay folder")
    parser.add_argument("--slam", type=Path, action="append", default=[], help="SLAM run folder")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    truth = slam_score.load_truth(args.archive, args.truth_root)
    frame = truth["frame"]
    answer_key = json.loads(args.targets.read_text())
    targets = targets_in_mission_frame(answer_key, frame["origin_world_enu_m"])
    report = {
        "label": LABEL,
        "recording_id": truth["recording_id"],
        "scene": {k: answer_key.get(k) for k in ("scene_id", "variant")},
        "frame": {
            "origin_world_enu_m": [round(float(v), 4) for v in frame["origin_world_enu_m"]],
            "method": frame["method"],
        },
        "people": compare_people(json.loads(args.sightings.read_text()), targets),
        "trajectory": trajectory(args.slam, args.archive, truth),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "truth.json").write_text(
        json.dumps(report, indent=1, default=slam_score._default) + "\n"
    )
    (args.out / "truth.md").write_text(markdown(report))
    print(markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
