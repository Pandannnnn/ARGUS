"""M2-OBS02 (#92) evidence helper: record a run's sightings, annotate one late, read back.

    obs02.py replay-check --detections D --depth D --slam D --out DIR
        A scratch backend database and data folder in DIR: migrate, start a run, ingest, then
        the controlled late annotation and the read-back (below). For recorded/replayed data.
    obs02.py annotate-late [--observation ID]
        The controlled late annotation on the database named by ARGUS_DATABASE_URL (the live
        console run's): a crop capture, then ``pending`` and ``completed`` states from a
        controlled annotator. Default: the first resolved sighting, else the first sighting.
    obs02.py readback --out DIR [--run-id ID]
        In fresh processes (the restart): ``argus-admin observations verify``, ``list`` and
        ``show`` of the first resolved sighting, then ``report.json``/``report.md`` in DIR.

The annotation is controlled (``controlled-annotator``), not model inference (#94). Nothing here
reads evaluator truth.
"""

import argparse
import json
import os
import subprocess
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _admin(*args: str, env: dict | None = None, check: bool = True) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "argus_backend.cli", "observations", *args],
        capture_output=True,
        text=True,
        env=env or os.environ.copy(),
        cwd=ROOT,
    )
    if check and proc.returncode not in (0, 1):
        raise SystemExit(f"argus-admin observations {' '.join(args)}: {proc.stderr}")
    return proc.returncode, proc.stdout


def annotate_late(observation_id: str | None) -> dict:
    from argus_backend.features.spatial_memory.annotations import (
        add_crop_capture,
        append_annotation,
    )
    from argus_backend.features.spatial_memory.models import (
        ObservationEstimateRecord,
        ObservationRecord,
    )
    from argus_backend.infrastructure.database import Database
    from argus_backend.infrastructure.settings import Settings
    from argus_contracts.observations import SemanticAnnotation
    from sqlalchemy import select

    settings = Settings.from_environment()
    database = Database(settings.database_url)
    try:
        with database.unit_of_work() as session:
            if observation_id is None:
                observation_id = session.scalars(
                    select(ObservationEstimateRecord.observation_id)
                    .where(ObservationEstimateRecord.status == "resolved")
                    .order_by(ObservationEstimateRecord.availability_time_ns)
                ).first()
                if observation_id is None:  # status is independent: any sighting will do
                    observation_id = session.scalars(
                        select(ObservationRecord.observation_id).order_by(
                            ObservationRecord.capture_time_ns, ObservationRecord.observation_id
                        )
                    ).first()
                if observation_id is None:
                    raise SystemExit("no sighting to annotate")
            observation_id = uuid.UUID(str(observation_id))
            capture_time = session.get(ObservationRecord, observation_id).capture_time_ns
            capture = add_crop_capture(session, settings.data_dir, observation_id)
        requested = datetime.now(UTC)
        common = {
            "annotation_id": str(uuid.uuid4()),
            "capture_id": str(capture.capture_id),
            "capture_time_ns": capture_time,
            "model": "controlled-annotator",
            "model_revision": "obs02-fixture-1",
            "precision": "n/a",
            "prompt_sha256": "sha256:" + "0" * 64,
            "requested_at": requested.isoformat(),
        }
        states = [
            SemanticAnnotation.model_validate(common | {"status": "pending"}),
            SemanticAnnotation.model_validate(
                common
                | {
                    "status": "completed",
                    "finished_at": (requested + timedelta(seconds=1)).isoformat(),
                    "raw_output": "CONTROLLED FIXTURE: not model output (#94 adds inference)",
                    "structured": {"controlled": True},
                }
            ),
        ]
        indices = []
        for state in states:
            with database.unit_of_work() as session:
                indices.append(append_annotation(session, state))
    finally:
        database.dispose()
    return {
        "observation_id": str(observation_id),
        "capture_id": str(capture.capture_id),
        "annotation_id": common["annotation_id"],
        "states": indices,
    }


def readback(out: Path, run_id: str | None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    extra = ["--run-id", run_id] if run_id else []
    code, verify_text = _admin("verify", *extra)
    report = json.loads(verify_text)
    _, list_text = _admin("list", *extra)
    sightings = json.loads(list_text)
    (out / "verify.json").write_text(verify_text)
    (out / "list.json").write_text(list_text)
    resolved = [s for s in sightings if s["status"] == "resolved"]
    trace = None
    if resolved:
        _, show_text = _admin("show", resolved[0]["observation_id"])
        trace = json.loads(show_text)
        (out / "trace-first-resolved.json").write_text(show_text)
    annotated = [
        {"observation_id": s["observation_id"], "states": [a["status"] for a in t["annotations"]]}
        for s, t in ((s, json.loads(_admin("show", s["observation_id"])[1])) for s in resolved)
        if t["annotations"]
    ]
    if not resolved and sightings:
        first = json.loads(_admin("show", sightings[0]["observation_id"])[1])
        if first["annotations"]:
            annotated.append(
                {
                    "observation_id": sightings[0]["observation_id"],
                    "states": [a["status"] for a in first["annotations"]],
                }
            )
    primary = Counter(s["unresolved_reason"] or "resolved" for s in sightings)
    every = Counter(r for s in sightings for r in (s["all_reasons"] or []))
    summary = {
        "verify": report,
        "verify_exit": code,
        "sightings": len(sightings),
        "resolved": len(resolved),
        "primary_outcome": dict(primary),
        "every_failing_input": dict(every),
        "localization_of_resolved": dict(Counter(s["localization"] for s in resolved)),
        "first_resolved_trace": trace,
        "annotated": annotated,
    }
    (out / "report.json").write_text(json.dumps(summary, indent=1, default=str) + "\n")
    lines = [
        "# M2-OBS02 read-back (fresh processes)",
        "",
        f"- verify: consistent={report['consistent']}, {report['observations']} observations, "
        f"{report['estimates']} estimates, {report['artifacts_checked']} artifacts checked, "
        f"memory revisions {report['memory_revisions']}, problems {report['problems']}, "
        f"orphans {len(report['orphan_files'])}",
        f"- sightings {len(sightings)}, resolved {len(resolved)}",
        f"- primary outcome: {dict(primary)}",
        f"- every failing input: {dict(every)}",
        f"- annotated (controlled, appended late): {annotated}",
        "",
        "| capture (s) | conf | depth (m) | outcome | east, north, up (m) |",
        "|---|---|---|---|---|",
    ]
    for s in sightings:
        pos = ", ".join(f"{v:.2f}" for v in s["position_enu"]) if s["position_enu"] else ""
        depth = f"{s['depth_m']:.2f}" if s["depth_m"] else ""
        lines.append(
            f"| {s['capture_time_ns'] / 1e9:.2f} | {s['confidence']:.3f} | {depth} | "
            f"{s['status'] if s['status'] == 'resolved' else s['unresolved_reason']} | {pos} |"
        )
    (out / "report.md").write_text("\n".join(lines) + "\n")
    return summary


def replay_check(args) -> int:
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
            label=f"obs02 replay-check {args.slam.name}",
        )
        run_id = str(run.run_id)
    database.dispose()
    ingest = [
        "ingest",
        "--detections",
        str(args.detections),
        "--depth",
        str(args.depth),
        "--slam",
        str(args.slam),
        *(["--no-airborne-gate"] if args.no_airborne_gate else []),
    ]
    code, text = _admin(*ingest, env=env)
    if code:
        raise SystemExit(text)
    (out / "ingest.json").write_text(text)
    annotation = annotate_late(None)
    (out / "annotation.json").write_text(json.dumps(annotation, indent=1) + "\n")
    _, again = _admin(*ingest, env=env)
    (out / "ingest-again.json").write_text(again)
    summary = readback(out / "readback", run_id)
    print(json.dumps({k: summary[k] for k in ("sightings", "resolved", "primary_outcome")}))
    print(f"verify consistent: {summary['verify']['consistent']}; report in {out}/readback")
    return 0 if summary["verify"]["consistent"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("replay-check")
    p.add_argument("--detections", type=Path, required=True)
    p.add_argument("--depth", type=Path, required=True)
    p.add_argument("--slam", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--no-airborne-gate", action="store_true", help="runs without PX4 references")
    p = sub.add_parser("annotate-late")
    p.add_argument("--observation")
    p = sub.add_parser("readback")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--run-id")
    args = parser.parse_args(argv)
    if args.command == "replay-check":
        return replay_check(args)
    if args.command == "annotate-late":
        print(json.dumps(annotate_late(args.observation), indent=1))
        return 0
    summary = readback(args.out, args.run_id)
    print(json.dumps({k: summary[k] for k in ("sightings", "resolved", "primary_outcome")}))
    return 0 if summary["verify"]["consistent"] else 1


if __name__ == "__main__":
    sys.exit(main())
