"""M2-VLM02 (#94) evidence helper: bind an annotation run at ingest, read it back, and check
that the live annotation worker never blocked the flight.

    vlm02.py replay-bind --detections D --depth D --slam S --annotations A --out DIR
        A scratch backend database and data folder in DIR: migrate, start a run, ingest the
        sightings, then bind the annotation run (twice: the second adds nothing), and read back
        in fresh processes. For recorded/replayed data.
    vlm02.py readback --out DIR [--run-id ID]
        On the database named by ARGUS_DATABASE_URL (the live console run's), in fresh
        processes: ``argus-admin observations verify``, ``list`` and ``annotations``, then
        ``report.json``/``report.md`` in DIR.
    vlm02.py gate --px4-run R --slam S --baseline-slam B --detector-run D --annotation-run A
                  --ingest J --out DIR
        The "never blocks" checks of the owner-approved contract: #93's live resource limits
        (``config/vlm/screening-criteria-v1.json``, ``live``) for the flight, the detector and
        ORB-SLAM3 against a baseline flight without the worker (``obs02-live-1``), and every
        airborne detector candidate recorded as a sighting. Owner amendment of 2026-12-10: swap
        is judged as growth over the armed span (≤ 256 MB), and if only the whole-GPU limit fails
        the verdict is "accepted dev-sample limit (GPU memory)", never a plain pass. The VLM's own
        latency is recorded, not gated.

Nothing here reads evaluator truth. The annotations come from the development model (Gemma 4
E2B, not admitted): their content is never evidence of VLM quality.
"""

import argparse
import dataclasses
import json
import os
import subprocess
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CRITERIA = ROOT / "config" / "vlm" / "screening-criteria-v1.json"


def _admin(*args: str, env: dict | None = None) -> str:
    proc = subprocess.run(
        [sys.executable, "-m", "argus_backend.cli", "observations", *args],
        capture_output=True,
        text=True,
        env=env or os.environ.copy(),
        cwd=ROOT,
    )
    if proc.returncode not in (0, 1):
        raise SystemExit(f"argus-admin observations {' '.join(args)}: {proc.stderr}")
    return proc.stdout


def readback(out: Path, run_id: str | None, env: dict | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    extra = ["--run-id", run_id] if run_id else []
    verify = json.loads(_admin("verify", *extra, env=env))
    sightings = json.loads(_admin("list", *extra, env=env))
    annotations = json.loads(_admin("annotations", *extra, env=env))
    for name, data in (
        ("verify.json", verify),
        ("list.json", sightings),
        ("annotations.json", annotations),
    ):
        (out / name).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    states = Counter()
    for a in annotations:
        code = (a["reason"] or "").split(":", 1)[0]
        states[(a["kind"], f"{a['status']}: {code}" if code else a["status"])] += 1
    late = [
        a
        for a in annotations
        if a["status"] == "completed" and a["observation_id"] and a["finished_at"]
    ]
    example = None
    if late:
        a = max(
            late,
            key=lambda v: (
                datetime.fromisoformat(v["finished_at"]) - datetime.fromisoformat(v["requested_at"])
            ),
        )
        trace = json.loads(_admin("show", a["observation_id"], env=env))
        example = {
            "observation_id": a["observation_id"],
            "sighting_capture_time_ns": trace["observation"]["capture_time_ns"],
            "annotation_capture_time_ns": a["capture_time_ns"],
            "crop_capture": trace["crop_captures"][0] if trace["crop_captures"] else None,
            "requested_at": a["requested_at"],
            "finished_at": a["finished_at"],
            "states": a["states"],
            "answer": a["answer"],
            "model": a["model"],
            "model_label": a["model_label"],
        }
        (out / "late-answer.json").write_text(json.dumps(example, indent=1) + "\n")
    api = api_readback(out, run_id)
    summary = {
        "api": api,
        "sightings": len(sightings),
        "resolved": sum(1 for s in sightings if s["status"] == "resolved"),
        "annotations": len(annotations),
        "states": {f"{k[0]} {k[1]}": v for k, v in sorted(states.items())},
        "periodic_with_sighting": sum(
            1 for a in annotations if a["kind"] == "periodic" and a["observation_id"]
        ),
        "labels": sorted({a["model_label"] for a in annotations}),
        "late_answer": example,
        "verify": {k: verify[k] for k in ("consistent", "problems", "orphan_files")}
        | {"frame_captures": verify.get("frame_captures")},
    }
    (out / "report.json").write_text(json.dumps(summary, indent=1) + "\n")
    lines = [
        "# M2-VLM02 read-back",
        "",
        f"- sightings: {summary['sightings']} ({summary['resolved']} resolved)",
        f"- annotations: {summary['annotations']}; labels: {summary['labels']}",
        f"- periodic annotations bound to a sighting: {summary['periodic_with_sighting']}",
        f"- verify: consistent {verify['consistent']}, {len(verify['problems'])} problems, "
        f"{len(verify['orphan_files'])} orphans, {verify.get('frame_captures')} frame captures",
        "",
        "| Kind and state | Count |",
        "|---|---|",
        *(f"| {k} | {v} |" for k, v in summary["states"].items()),
        "",
    ]
    (out / "report.md").write_text("\n".join(lines))
    return summary


def api_readback(out: Path, run_id: str | None) -> dict:
    """The read-only API over the same database, as an operator (a throwaway credential in
    ``out``): what the dashboard's Sightings list receives."""

    from argus_backend.app import create_app
    from argus_backend.infrastructure.auth import PrincipalStore
    from argus_backend.infrastructure.settings import Settings
    from argus_contracts import PrincipalKind
    from fastapi.testclient import TestClient

    principals = out / "api-principals.json"
    principals.unlink(missing_ok=True)
    _, token = PrincipalStore(principals).add(PrincipalKind.OPERATOR)
    settings = dataclasses.replace(Settings.from_environment(), principals_file=principals)
    headers = {"Authorization": f"Bearer {token}"}
    query = f"?run_id={run_id}" if run_id else ""
    try:
        with TestClient(create_app(settings)) as client:
            sightings = client.get(f"/api/v1/sightings{query}", headers=headers).json()
            annotations = client.get(f"/api/v1/annotations{query}", headers=headers).json()
            pictures = Counter()
            for s in sightings:
                reply = client.get(
                    f"/api/v1/sightings/{s['observation_id']}/picture", headers=headers
                )
                pictures[
                    reply.json()["view"] if reply.status_code == 200 else reply.status_code
                ] += 1
    finally:
        principals.unlink(missing_ok=True)
    (out / "api-sightings.json").write_text(json.dumps(sightings, indent=1) + "\n")
    described = [s for s in sightings if s["annotation"]]
    return {
        "sightings": len(sightings),
        "with_annotation": len(described),
        "annotation_states": dict(Counter(s["annotation"]["status"] for s in described)),
        "pictures": dict(pictures),
        "annotations": len(annotations),
        "labels": sorted({s["annotation"]["model_label"] for s in described}),
    }


def replay_bind(args) -> int:
    out = args.out.resolve()
    if out.exists():
        raise SystemExit(f"{out} exists")
    (out / "data").mkdir(parents=True)
    env = os.environ.copy() | {
        "ARGUS_DATABASE_URL": f"sqlite:///{out / 'argus.db'}",
        "ARGUS_DATA_DIR": str(out / "data"),
    }
    os.environ.update(env)
    from argus_backend.features.runs.models import ClockKind
    from argus_backend.features.runs.repository import add_run
    from argus_backend.infrastructure.database import Database
    from argus_backend.infrastructure.migrations import upgrade_to_head

    upgrade_to_head(env["ARGUS_DATABASE_URL"])
    database = Database(env["ARGUS_DATABASE_URL"])
    with database.unit_of_work() as session:
        run = add_run(
            session,
            run_id=uuid.uuid4(),
            clock_kind=ClockKind.SIMULATION,
            created_at=datetime.now(UTC),
            label=f"vlm02 replay-bind {args.annotations.name}",
        )
        run_id = str(run.run_id)
    database.dispose()
    sources = ["--detections", str(args.detections), "--depth", str(args.depth)]
    sources += ["--slam", str(args.slam)]
    ingest = json.loads(_admin("ingest", *sources, env=env))
    (out / "ingest.json").write_text(json.dumps(ingest, indent=1) + "\n")
    before = json.loads(_admin("list", "--run-id", run_id, env=env))
    bound = json.loads(_admin("bind-annotations", "--annotations", str(args.annotations), env=env))
    (out / "bind.json").write_text(json.dumps(bound, indent=1) + "\n")
    again = json.loads(_admin("bind-annotations", "--annotations", str(args.annotations), env=env))
    (out / "bind-again.json").write_text(json.dumps(again, indent=1) + "\n")
    after = json.loads(_admin("list", "--run-id", run_id, env=env))
    summary = readback(out / "readback", run_id, env)
    summary["estimates_unchanged_by_binding"] = before == after
    summary["bind"] = bound
    summary["bind_again_appended"] = again["states_appended"]
    (out / "readback" / "report.json").write_text(json.dumps(summary, indent=1) + "\n")
    keys = ("sightings", "annotations", "states", "estimates_unchanged_by_binding")
    print(json.dumps({k: summary[k] for k in keys} | {"bind": bound}, indent=1))
    print(f"verify consistent: {summary['verify']['consistent']}; report in {out}/readback")
    return 0 if summary["verify"]["consistent"] and before == after else 1


# -- the live "never blocks" checks ------------------------------------------------------


def _load(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.is_file() else None


def _check(name, value, limit, kind, note=""):
    if value is None:
        return {"check": name, "value": None, kind: limit, "passed": False, "note": "not measured"}
    passed = {"min": value >= limit, "max": value <= limit, "equals": value == limit}[kind]
    return {"check": name, "value": value, kind: limit, "passed": passed, "note": note}


def slam_timing(slam: Path) -> dict:
    """ORB-SLAM3 timing and tracking events of one #91 run (``pass-marks.json`` and
    ``records.jsonl``)."""

    marks = _load(slam / "pass-marks.json") or {}
    latency = marks.get("latency", {})
    lost = resets = 0
    records = slam / "records.jsonl"
    if records.is_file():
        for line in records.read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("record_type") == "session_event":
                event = r.get("record", {})
                lost += event.get("tracking") == "lost"
                resets += event.get("kind") == "reset"
    return {
        "passed": marks.get("passed"),
        "marks": {k: v.get("pass") for k, v in marks.get("marks", {}).items()},
        "tracking_ms_p95": (latency.get("processing_ms") or {}).get("p95"),
        "capture_to_pose_ms_p95": (latency.get("capture_to_pose_ms") or {}).get("p95"),
        "capture_to_pose_growth_ms": latency.get("growth_over_run_ms"),
        "dropped_frames": latency.get("final_dropped_inputs"),
        "lost_events": lost,
        "resets": resets,
    }


GPU_CHECK = "GPU memory used MB (whole GPU)"
ACCEPTED = "accepted dev-sample limit (GPU memory)"


def decide(checks: list[dict]) -> str:
    """``passed``; the owner's accepted development-sample limit (only the GPU check failed,
    and it was measured); or ``failed``."""

    failed = [c for c in checks if not c["passed"]]
    if not failed:
        return "passed"
    if [c["check"] for c in failed] == [GPU_CHECK] and failed[0]["value"] is not None:
        return ACCEPTED
    return "failed"


def swap_growth(px4_run: Path) -> dict:
    """Swap growth over the armed span: the sampler's ``resources.jsonl`` against the flight's
    ``timeline.jsonl`` (owner amendment of 2026-12-10: growth, not absolute use)."""

    out = {"growth_mb": None, "at_arming_mb": None, "max_mb": None, "armed_span_wall": None}
    samples, timeline = px4_run / "resources.jsonl", px4_run / "timeline.jsonl"
    if not samples.is_file() or not timeline.is_file():
        return out
    armed = [
        r["wall"]
        for r in (json.loads(x) for x in timeline.read_text().splitlines() if x.strip())
        if r.get("armed")
    ]
    if not armed:
        return out
    start, end = min(armed), max(armed)
    rows = [json.loads(x) for x in samples.read_text().splitlines() if x.strip()]
    swap = [
        (r["wall"], r["system"]["swap_used_mb"])
        for r in rows
        if (r.get("system") or {}).get("swap_used_mb") is not None
    ]
    before = [v for w, v in swap if w <= start]
    during = [v for w, v in swap if start <= w <= end]
    if not during:
        return out
    base = before[-1] if before else during[0]
    return {
        "growth_mb": max(during) - base,
        "at_arming_mb": base,
        "max_mb": max(during),
        "armed_span_wall": [start, end],
    }


def gate(args) -> int:
    live = json.loads(CRITERIA.read_text())["live"]
    resources = _load(args.px4_run / "resources-summary.json") or {}
    detector = _load(args.detector_run / "summary.json") or {}
    annotation = _load(args.annotation_run / "summary.json") or {}
    ingest = _load(args.ingest) or {}
    run, base = slam_timing(args.slam), slam_timing(args.baseline_slam)
    system, gpu = resources.get("system", {}), resources.get("gpu", {})
    swap = swap_growth(args.px4_run)
    rtf = resources.get("real_time_factor", {})
    ratio = (
        round(run["tracking_ms_p95"] / base["tracking_ms_p95"], 3)
        if run["tracking_ms_p95"] is not None and base["tracking_ms_p95"]
        else None
    )

    def extra(key):
        return None if run[key] is None or base[key] is None else run[key] - base[key]

    checks = [
        _check("flight passed (#91 pass marks)", run["passed"], True, "equals"),
        _check("sampled duration s", resources.get("duration_s"), live["duration_s_min"], "min"),
        _check("real-time factor mean", rtf.get("mean"), live["real_time_factor_mean_min"], "min"),
        _check("real-time factor minimum", rtf.get("min"), live["real_time_factor_min_min"], "min"),
        _check(
            GPU_CHECK,
            gpu.get("mem_used_mb_max"),
            live["gpu_mem_used_mb_max"],
            "max",
        ),
        _check(
            "memory available MB (minimum)",
            system.get("mem_available_mb_min"),
            live["mem_available_mb_min_min"],
            "min",
        ),
        _check(
            "swap growth during the flight MB",
            swap["growth_mb"],
            live["swap_used_mb_max"],
            "max",
            "owner amendment of 2026-12-10: growth over the armed span, not absolute use "
            f"(at arming {swap['at_arming_mb']} MB, maximum {swap['max_mb']} MB)",
        ),
        _check(
            "PX4 battery_status stale samples",
            (resources.get("px4_battery_stale") or {}).get("samples"),
            live["px4_battery_stale_samples_max"],
            "max",
        ),
        _check(
            "detector selections per simulated second",
            detector.get("selected_per_sim_s"),
            live["detector_selected_per_sim_s_min"],
            "min",
        ),
        _check(
            "detector skipped",
            (detector.get("status") or {}).get("skipped"),
            live["detector_skipped_max"],
            "max",
        ),
        _check(
            "detector failed",
            (detector.get("status") or {}).get("failed"),
            live["detector_failed_max"],
            "max",
        ),
        _check(
            "ORB-SLAM3 tracking ms p95, this flight / baseline flight without the worker",
            ratio,
            live["slam_tracking_ms_p95_ratio_max"],
            "max",
            f"processing p95 {run['tracking_ms_p95']} vs baseline {base['tracking_ms_p95']} ms "
            "(--baseline-slam, e.g. obs02-live-1 at 5 m: not the same flight without the worker)",
        ),
        _check(
            "ORB-SLAM3 extra lost-tracking events",
            extra("lost_events"),
            live["slam_lost_events_extra_max"],
            "max",
        ),
        _check(
            "ORB-SLAM3 extra dropped frames",
            extra("dropped_frames"),
            live["slam_dropped_frames_extra_max"],
            "max",
        ),
        _check(
            "every airborne detector candidate recorded as a sighting",
            None
            if ingest.get("observations_added") is None
            else ingest["observations_added"]
            + ingest.get("already_recorded", 0)
            + sum((ingest.get("excluded_not_airborne") or {}).values()),
            detector.get("candidates"),
            "equals",
            "sightings added + already recorded + excluded outside the airborne window "
            f"({ingest.get('excluded_not_airborne')}) = the detector's candidates",
        ),
    ]
    recorded = {
        "annotation_requests": annotation.get("requests"),
        "status": annotation.get("status"),
        "reasons": annotation.get("reasons"),
        "by_kind": annotation.get("by_kind"),
        "completed_request_ms": annotation.get("completed_request_ms"),
        "queue_wait_ms": annotation.get("queue_wait_ms"),
        "evidence_age_ms": annotation.get("evidence_age_ms"),
        "model_load_s": (annotation.get("run") or {}).get("model_load_s"),
        "process": annotation.get("process"),
        "worker_cpu_rss": (resources.get("components") or {}).get("vlm-worker"),
        "slam": run,
        "slam_baseline": base,
        "swap": swap,
    }
    verdict = decide(checks)
    report = {
        "criteria": str(CRITERIA.relative_to(ROOT)),
        "checks": checks,
        "passed": verdict == "passed",
        "verdict": verdict,
        "recorded_not_gated": recorded,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "gate.json").write_text(json.dumps(report, indent=1) + "\n")
    lines = ["# M2-VLM02 never-blocks checks", "", "| Check | Value | Limit | Result |"]
    lines.append("|---|---|---|---|")
    for c in checks:
        kind = next(k for k in ("min", "max", "equals") if k in c)
        result = "pass" if c["passed"] else ("not measured" if c["value"] is None else "FAIL")
        lines.append(f"| {c['check']} | {c['value']} | {kind} {c[kind]} | {result} |")
    lines += ["", f"**Verdict:** {verdict}", ""]
    if verdict == ACCEPTED:
        lines += [
            "Only the whole-GPU limit was exceeded and every other check passed: by the owner's "
            "amendment of 2026-12-10 this is an accepted limit of the development-sample model "
            "(Gemma 4 E2B). It is not a pass; M3's trained model must meet the limit.",
            "",
        ]
    text = "\n".join(lines)
    (args.out / "gate.md").write_text(text)
    print(text)
    print(json.dumps(recorded, indent=1, default=str))
    return 0 if verdict in ("passed", ACCEPTED) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("replay-bind")
    for name in ("detections", "depth", "slam", "annotations", "out"):
        p.add_argument(f"--{name}", type=Path, required=True)
    p = sub.add_parser("readback")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--run-id")
    p = sub.add_parser("gate")
    for name in (
        "px4-run",
        "slam",
        "baseline-slam",
        "detector-run",
        "annotation-run",
        "ingest",
        "out",
    ):
        p.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "replay-bind":
        return replay_bind(args)
    if args.command == "readback":
        summary = readback(args.out, args.run_id)
        print(json.dumps({k: summary[k] for k in ("sightings", "annotations", "states")}, indent=1))
        return 0 if summary["verify"]["consistent"] else 1
    return gate(args)


if __name__ == "__main__":
    sys.exit(main())
