#!/usr/bin/env python3
"""Check the live single-UAV coexistence gate for one VLM checkpoint (M2-VLM01, #93). Offline.

    python3 experiments/evaluation/vlm_live_gate.py --criteria config/vlm/screening-criteria-v1.json \\
        --flight-run data/runs/vlm01-live-256m-1 --detector-run data/runs/vlm01-live-256m-1-detector \\
        --vlm-run data/runs/vlm01-live-256m-1-vlm \\
        --slam-baseline <ORB-SLAM3 timing without the VLM> --slam-run <ORB-SLAM3 timing with it> \\
        --out data/runs/vlm01-live-256m-1-gate

It reads what the runs already wrote: the flight's ``summary.json`` and the resource sampler's
``resources-summary.json`` (``sitl_executor.sh``), the detector's and the VLM worker's
``summary.json``, and two ORB-SLAM3 timing summaries from #91's runtime, one from a flight
without the VLM worker and one from this flight. Each check compares one measured value with
``live`` in the criteria file. The gate passes only when every check passes; a check whose
input is missing is ``not measured``, which fails the gate, never passes it.

The ORB-SLAM3 timing summary is JSON with ``tracking_ms`` (``{"p95": ...}``), ``lost_events``
and ``dropped_frames``. #91 owns how its runtime produces those numbers; until it lands, the
SLAM checks are ``not measured``.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path


def load(path: Path | None) -> dict | None:
    if path is None or not Path(path).is_file():
        return None
    return json.loads(Path(path).read_text())


def get(data: dict | None, *keys):
    for key in keys:
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def check(name: str, value, limit, kind: str, note: str = "") -> dict:
    if value is None:
        return {"check": name, "value": None, kind: limit, "passed": False, "note": "not measured"}
    if kind == "min":
        ok = value >= limit
    elif kind == "max":
        ok = value <= limit
    else:
        ok = value == limit
    return {"check": name, "value": value, kind: limit, "passed": ok, "note": note}


def evaluate(criteria: dict, flight, resources, detector, vlm, slam_base, slam_run) -> list[dict]:
    live = criteria["live"]
    checks = [
        check("flight result", get(flight, "result"), live["flight_result"], "equals"),
        check(
            "sampled duration s",
            get(resources, "duration_s"),
            live["duration_s_min"],
            "min",
        ),
        check(
            "real-time factor mean",
            get(resources, "real_time_factor", "mean"),
            live["real_time_factor_mean_min"],
            "min",
        ),
        check(
            "real-time factor minimum",
            get(resources, "real_time_factor", "min"),
            live["real_time_factor_min_min"],
            "min",
        ),
        check(
            "GPU memory used MB (whole GPU)",
            get(resources, "gpu", "mem_used_mb_max"),
            live["gpu_mem_used_mb_max"],
            "max",
        ),
        check(
            "memory available MB (minimum)",
            get(resources, "system", "mem_available_mb_min"),
            live["mem_available_mb_min_min"],
            "min",
        ),
        check(
            "swap used MB",
            get(resources, "system", "swap_used_mb_max"),
            live["swap_used_mb_max"],
            "max",
        ),
        check(
            "PX4 battery_status stale samples",
            get(resources, "px4_battery_stale", "samples"),
            live["px4_battery_stale_samples_max"],
            "max",
        ),
    ]
    per_s = get(detector, "selected_per_sim_s")
    checks += [
        check(
            "detector selections per simulated second",
            per_s,
            live["detector_selected_per_sim_s_min"],
            "min",
        ),
        check(
            "detector skipped",
            get(detector, "status", "skipped"),
            live["detector_skipped_max"],
            "max",
        ),
        check(
            "detector failed", get(detector, "status", "failed"), live["detector_failed_max"], "max"
        ),
        check(
            "VLM completed requests",
            get(vlm, "status", "completed"),
            live["vlm_completed_min"],
            "min",
        ),
        check("VLM failed requests", get(vlm, "status", "failed"), live["vlm_failed_max"], "max"),
        check(
            "VLM request ms p95",
            get(vlm, "request_ms", "p95"),
            live["vlm_request_ms_p95_max"],
            "max",
        ),
        check(
            "VLM evidence age ms p95",
            get(vlm, "evidence_age_ms", "p95"),
            live["vlm_evidence_age_ms_p95_max"],
            "max",
        ),
    ]
    base_p95 = get(slam_base, "tracking_ms", "p95")
    run_p95 = get(slam_run, "tracking_ms", "p95")
    ratio = round(run_p95 / base_p95, 3) if base_p95 and run_p95 is not None else None

    def extra(key):
        a, b = get(slam_base, key), get(slam_run, key)
        return None if a is None or b is None else b - a

    checks += [
        check(
            "ORB-SLAM3 tracking ms p95, with / without the VLM",
            ratio,
            live["slam_tracking_ms_p95_ratio_max"],
            "max",
        ),
        check(
            "ORB-SLAM3 extra lost-tracking events",
            extra("lost_events"),
            live["slam_lost_events_extra_max"],
            "max",
        ),
        check(
            "ORB-SLAM3 extra dropped frames",
            extra("dropped_frames"),
            live["slam_dropped_frames_extra_max"],
            "max",
        ),
    ]
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--criteria", type=Path, required=True)
    parser.add_argument("--flight-run", type=Path, required=True)
    parser.add_argument("--detector-run", type=Path, required=True)
    parser.add_argument("--vlm-run", type=Path, required=True)
    parser.add_argument("--slam-baseline", type=Path)
    parser.add_argument("--slam-run", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    criteria = json.loads(args.criteria.read_text())
    vlm = load(args.vlm_run / "summary.json")
    checks = evaluate(
        criteria,
        load(args.flight_run / "summary.json"),
        load(args.flight_run / "resources-summary.json"),
        load(args.detector_run / "summary.json"),
        vlm,
        load(args.slam_baseline),
        load(args.slam_run),
    )
    vlm_run = load(args.vlm_run / "run.json") or {}
    report = {
        "criteria_id": criteria["criteria_id"],
        "criteria_sha256": "sha256:" + hashlib.sha256(args.criteria.read_bytes()).hexdigest(),
        "config_id": get(vlm_run, "config", "config_id"),
        "vlm_process": get(vlm, "process"),
        "checks": checks,
        "passed": all(c["passed"] for c in checks),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "gate.json").write_text(json.dumps(report, indent=2) + "\n")
    lines = [
        f"# Live coexistence gate: {report['config_id']}",
        "",
        "| Check | Value | Limit | Result |",
        "|---|---|---|---|",
    ]
    for c in checks:
        kind = next(k for k in ("min", "max", "equals") if k in c)
        result = "pass" if c["passed"] else ("not measured" if c["value"] is None else "FAIL")
        lines.append(f"| {c['check']} | {c['value']} | {kind} {c[kind]} | {result} |")
    lines += ["", f"**Gate passed:** {report['passed']}", ""]
    text = "\n".join(lines)
    (args.out / "gate.md").write_text(text)
    print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
