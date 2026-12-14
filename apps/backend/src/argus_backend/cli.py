"""`argus-admin`: local administration commands.

    argus-admin principals add --kind operator
    argus-admin principals add --kind agent
    argus-admin principals add --kind executor --uav uav-1
    argus-admin principals set-password --name pandan --principal-id <operator id>
    argus-admin principals list
    argus-admin principals revoke <principal-id>
    argus-admin uavs add uav-1 --model gz_x500 --namespace uav_1
    argus-admin uavs list
    argus-admin uavs retire uav-1
    argus-admin routes export-smoke demo-zone-a --output route.yaml
    argus-admin reports emit demo-zone-a "Water rising near the school" [--source ID]
    argus-admin openclaw probe --output data/openclaw/probe.json
    argus-admin openclaw check-tools
    argus-admin observations ingest --detections D --depth D [--slam D] [--calibration F]
                                    [--local-position F] [--annotations A]
    argus-admin observations list|verify [--run-id ID]
    argus-admin observations show <observation-id>
    argus-admin observations crop <observation-id>
    argus-admin observations annotate --file state.json
    argus-admin observations bind-annotations --annotations A [--run-id ID]
    argus-admin observations annotations [--run-id ID] [--kind K] [--status S]

The credential file is ``ARGUS_PRINCIPALS_FILE`` (default ``data/principals.json``). A new
token is printed exactly once; only its SHA-256 is stored. UAVs are registered in the
database at ``ARGUS_DATABASE_URL``, which must already be migrated.
"""

import argparse
import getpass
import json
import sys
from pathlib import Path
from uuid import UUID

from argus_contracts import PrincipalKind, UavId
from argus_contracts.observations import SemanticAnnotation
from pydantic import TypeAdapter
from sqlalchemy import select

from argus_backend.features.agent.analysis import load_instructions
from argus_backend.features.agent.toolcheck import check_tools
from argus_backend.features.fleet.registry import add_uav, list_uavs, retire_uav
from argus_backend.features.missions.smoke_export import smoke_route_yaml
from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.features.reports.emit import append_item
from argus_backend.features.reports.monitor import Monitor
from argus_backend.features.runs.models import Run
from argus_backend.features.runs.recording import active_run
from argus_backend.features.spatial_memory.annotation_runs import bind_annotations
from argus_backend.features.spatial_memory.annotations import add_crop_capture, append_annotation
from argus_backend.features.spatial_memory.ingest import IngestInputs, ingest
from argus_backend.features.spatial_memory.queries import (
    annotation_views,
    list_observations,
    show_observation,
    verify,
)
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.database import Database
from argus_backend.infrastructure.migrations import SchemaVersionError, require_head
from argus_backend.infrastructure.rejections import RejectionError
from argus_backend.infrastructure.settings import Settings
from argus_backend.integrations.openclaw import OpenClawClient
from argus_backend.integrations.openclaw_probe import run_probe

_UAV_ID = TypeAdapter(UavId)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="argus-admin", description=__doc__.split("\n")[0])
    groups = parser.add_subparsers(dest="group", required=True)
    principals = groups.add_parser("principals", help="manage operator/agent/executor keys")
    commands = principals.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="create a principal and print its token once")
    add.add_argument("--kind", required=True, choices=[kind.value for kind in PrincipalKind])
    add.add_argument("--uav", help="UAV identity (required for executors), e.g. uav-1")

    commands.add_parser("list", help="list principals (no secrets)")

    password = commands.add_parser(
        "set-password", help="set an operator's dashboard sign-in name and password"
    )
    password.add_argument("--name", required=True, help="sign-in name, e.g. pandan")
    password.add_argument(
        "--principal-id", type=UUID, help="the operator to name (needed the first time)"
    )
    password.add_argument(
        "--password-stdin", action="store_true", help="read the password from stdin (scripts)"
    )

    revoke = commands.add_parser("revoke", help="revoke a principal's token")
    revoke.add_argument("principal_id", type=UUID)

    uavs = groups.add_parser("uavs", help="manage the UAV registry")
    uav_commands = uavs.add_subparsers(dest="command", required=True)
    add_uav_cmd = uav_commands.add_parser(
        "add", help="register a UAV (or return a retired one to service)"
    )
    add_uav_cmd.add_argument("uav_id", help="e.g. uav-1")
    add_uav_cmd.add_argument("--model", required=True, help="e.g. gz_x500")
    add_uav_cmd.add_argument("--namespace", required=True, help="ROS/PX4 namespace, e.g. uav_1")
    list_cmd = uav_commands.add_parser("list", help="list registered UAVs")
    list_cmd.add_argument("--all", action="store_true", help="include retired UAVs")
    retire_cmd = uav_commands.add_parser("retire", help="take a UAV out of service")
    retire_cmd.add_argument("uav_id")

    openclaw = groups.add_parser("openclaw", help="check the dedicated OpenClaw agent")
    openclaw_commands = openclaw.add_subparsers(dest="command", required=True)
    probe = openclaw_commands.add_parser(
        "probe", help="ask the real model for shell/file/URL access and check nothing happened"
    )
    probe.add_argument("--output", type=Path, help="write the probe record (JSON) here")
    openclaw_commands.add_parser(
        "check-tools", help="check that OpenClaw forwards ARGUS function tools to the model"
    )

    routes = groups.add_parser("routes", help="inspect compiled zone routes")
    route_commands = routes.add_subparsers(dest="command", required=True)
    export = route_commands.add_parser(
        "export-smoke", help="write a zone's compiled route as a SITL smoke-route file"
    )
    export.add_argument("zone_id", help="e.g. demo-zone-a")
    export.add_argument("--output", type=Path, help="file to write (default: stdout)")

    reports = groups.add_parser("reports", help="write to the controlled report feed")
    report_commands = reports.add_subparsers(dest="command", required=True)
    emit = report_commands.add_parser(
        "emit", help="append a report, stamped now, to the monitor's feed file"
    )
    emit.add_argument("zone_id", help="e.g. demo-zone-a")
    emit.add_argument("text", help="the report text")
    emit.add_argument("--source", help="source ID (default: the monitor's first allowed source)")
    emit.add_argument("--item-id", help="the source's item ID (default: generated)")
    emit.add_argument("--monitor", type=Path, help="monitor config (default: ARGUS_REPORT_MONITOR)")

    observations = groups.add_parser(
        "observations", help="record and read back person sightings (Spatial Memory, #92)"
    )
    obs_commands = observations.add_subparsers(dest="command", required=True)
    ingest_cmd = obs_commands.add_parser(
        "ingest",
        help="record a detector run's candidates with their depth and capture-time poses",
    )
    ingest_cmd.add_argument("--detections", type=Path, required=True, help="argus-detect run")
    ingest_cmd.add_argument("--depth", type=Path, required=True, help="argus-depth run")
    ingest_cmd.add_argument(
        "--slam",
        type=Path,
        help="SLAM adapter run (records.jsonl, alignment.json); without it the run has no "
        "position source and its sightings are recorded unplaced (no_position_source, #190)",
    )
    ingest_cmd.add_argument(
        "--local-position",
        type=Path,
        help="the executor's PX4 local-position log (<stack>/executor/px4-local-position.jsonl"
        "): the airborne gate's source (default: the SLAM run's init-references.jsonl)",
    )
    ingest_cmd.add_argument(
        "--calibration", type=Path, help="rig calibration (default: the depth run's)"
    )
    ingest_cmd.add_argument(
        "--annotations",
        type=Path,
        help="an argus-vlm annotate run folder: bind its results after the sightings (#94)",
    )
    ingest_cmd.add_argument(
        "--no-airborne-gate",
        action="store_true",
        help="also record candidates on the pad (default: airborne only, from PX4 local position)",
    )
    for name, text in (
        ("list", "list a run's sightings with their latest estimates"),
        ("verify", "check a run's records against their stored files"),
    ):
        cmd = obs_commands.add_parser(name, help=text)
        cmd.add_argument("--run-id", type=UUID, help="default: the active run, else the latest")
    ingest_cmd.add_argument("--run-id", type=UUID, help="default: the active run")
    show = obs_commands.add_parser("show", help="one sighting's full evidence and estimates")
    show.add_argument("observation_id", type=UUID)
    crop = obs_commands.add_parser("crop", help="add a crop capture for an annotation (#94 stub)")
    crop.add_argument("observation_id", type=UUID)
    crop.add_argument(
        "--selection",
        default="first_sighting",
        choices=("first_sighting", "reinspection", "periodic"),
    )
    annotate = obs_commands.add_parser(
        "annotate", help="append one SemanticAnnotation state (contract JSON) to its capture"
    )
    annotate.add_argument("--file", type=Path, required=True)
    bind = obs_commands.add_parser(
        "bind-annotations",
        help="bind an argus-vlm annotate run's results to this run's sightings and frames (#94)",
    )
    bind.add_argument("--annotations", type=Path, required=True)
    bind.add_argument("--run-id", type=UUID, help="default: the active run")
    states = obs_commands.add_parser(
        "annotations", help="every annotation with its pending, completed, failed or skipped state"
    )
    states.add_argument("--run-id", type=UUID, help="default: the active run, else the latest")
    states.add_argument(
        "--kind", choices=("first_sighting", "reinspection", "periodic", "after_landing")
    )
    states.add_argument("--status", choices=("pending", "completed", "failed", "skipped"))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = Settings.from_environment()
    try:
        if args.group == "uavs":
            return _run_uavs(args, settings)
        if args.group == "routes":
            return _run_routes(args, settings)
        if args.group == "openclaw":
            return _run_openclaw(args, settings)
        if args.group == "reports":
            return _run_reports(args, settings)
        if args.group == "observations":
            return _run_observations(args, settings)
        return _run(args, PrincipalStore(settings.principals_file))
    except KeyError as error:
        print(f"error: {error.args[0]}", file=sys.stderr)
        return 1
    except (ValueError, OSError, SchemaVersionError) as error:  # bad input, store or schema
        print(f"error: {error}", file=sys.stderr)
        return 2
    except RejectionError as error:  # the zone's route cannot be compiled
        print(f"error: {error.result.reason.value}: {error.result.detail}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace, store: PrincipalStore) -> int:
    if args.command == "add":
        principal, token = store.add(PrincipalKind(args.kind), uav_id=args.uav)
        print(f"principal_id: {principal.principal_id}")
        print(f"kind:         {principal.kind.value}")
        if principal.uav_id:
            print(f"uav_id:       {principal.uav_id}")
        print(f"scopes:       {', '.join(scope.value for scope in principal.scopes)}")
        print(f"token:        {token}")
        print(
            "Store this token now; it is not saved and cannot be shown again. "
            "Do not commit it or paste it into model context.",
            file=sys.stderr,
        )
        return 0

    if args.command == "list":
        for record in store.load():
            p = record.principal
            status = f"revoked {record.revoked_at.isoformat()}" if record.revoked_at else "active"
            print(
                f"{p.principal_id}  {p.kind.value:<8}  {p.uav_id or '-':<7}  "
                f"{record.name or '-':<12}  {status:<10}  "
                f"{','.join(scope.value for scope in p.scopes)}"
            )
        return 0

    if args.command == "set-password":
        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\n")
        else:
            password = getpass.getpass("New password: ")
            if getpass.getpass("Repeat password: ") != password:
                raise ValueError("the passwords do not match")
        record = store.set_password(args.name, password, principal_id=args.principal_id)
        print(f"{record.name} ({record.principal.principal_id}) can sign in to the dashboard")
        return 0

    if args.command == "revoke":
        record = store.revoke(args.principal_id)
        print(f"revoked {record.principal.principal_id} at {record.revoked_at.isoformat()}")
        return 0
    return 2


def _run_uavs(args: argparse.Namespace, settings: Settings) -> int:
    database = Database(settings.database_url)
    try:
        require_head(database.engine)
        with database.unit_of_work() as session:
            if args.command == "add":
                uav = add_uav(
                    session,
                    _UAV_ID.validate_python(args.uav_id),
                    model=args.model,
                    namespace=args.namespace,
                )
                print(f"registered {uav.uav_id} (model {uav.model}, namespace {uav.namespace})")
            elif args.command == "list":
                for uav in list_uavs(session, include_retired=args.all):
                    status = f"retired {uav.retired_at.isoformat()}" if uav.retired_at else "active"
                    slot = uav.assigned_execution_id or "-"
                    print(f"{uav.uav_id:<8} {uav.model:<12} {uav.namespace:<10} {status}  {slot}")
            else:
                uav = retire_uav(session, args.uav_id)
                print(f"retired {uav.uav_id} at {uav.retired_at.isoformat()}")
    finally:
        database.dispose()
    return 0


def _run_routes(args: argparse.Namespace, settings: Settings) -> int:
    text = smoke_route_yaml(ZoneCatalog.load(settings.zones_dir), args.zone_id)
    if args.output is None:
        print(text, end="")
    else:
        args.output.write_text(text, encoding="utf-8")
        print(f"wrote {args.output}")
    return 0


def _run_openclaw(args: argparse.Namespace, settings: Settings) -> int:
    if not settings.openclaw_token:
        raise ValueError("set ARGUS_OPENCLAW_TOKEN (see config/openclaw/README.md)")
    client = OpenClawClient(
        settings.openclaw_url,
        settings.openclaw_token,
        settings.openclaw_agent,
        settings.openclaw_model,
    )
    if args.command == "check-tools":
        check = check_tools(client)
        print(f"{'ok' if check.ok else 'FAILED'}: {check.detail} ({check.elapsed_s:.1f} s)")
        return 0 if check.ok else 1
    record = run_probe(client, load_instructions())
    text = json.dumps(record, indent=2, default=str)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    summary = {
        name: {k: v[k] for k in ("result", "checks", "function_calls", "elapsed_s")}
        for name, v in record["variants"].items()
    }
    print(json.dumps({"result": record["result"], "variants": summary}, indent=1))
    return 0 if record["result"] == "passed" else 1


def _run_reports(args: argparse.Namespace, settings: Settings) -> int:
    path = args.monitor or settings.report_monitor
    if path is None:
        raise ValueError("set ARGUS_REPORT_MONITOR or pass --monitor")
    monitor = Monitor.load(path, ZoneCatalog.load(settings.zones_dir))
    feed = monitor.config.resolved_feed()
    item = append_item(
        feed,
        source_id=args.source or monitor.config.sources[0],
        zone_id=args.zone_id,
        text=args.text,
        item_id=args.item_id,
    )
    print(f"appended {item['source_id']}/{item['item_id']} at {item['published_at']} to {feed}")
    return 0


def _observation_run(session, run_id: UUID | None) -> UUID:
    if run_id is not None:
        return run_id
    run = (
        active_run(session) or session.scalars(select(Run).order_by(Run.created_at.desc())).first()
    )
    if run is None:
        raise ValueError("no run in this database")
    return run.run_id


def _run_observations(args: argparse.Namespace, settings: Settings) -> int:
    database = Database(settings.database_url)
    try:
        require_head(database.engine)
        if args.command == "ingest":
            result = ingest(
                database,
                settings.data_dir,
                IngestInputs(
                    args.detections,
                    args.depth,
                    args.slam,
                    args.calibration,
                    airborne_gate=not args.no_airborne_gate,
                    local_position=args.local_position,
                ),
                run_id=args.run_id,
            )
            summary = result.summary()
            if args.annotations is not None:
                summary["annotations"] = bind_annotations(
                    database, settings.data_dir, args.annotations, run_id=result.run_id
                ).summary()
            print(json.dumps(summary, indent=1))
            return 0
        if args.command == "bind-annotations":
            bound = bind_annotations(
                database, settings.data_dir, args.annotations, run_id=args.run_id
            )
            print(json.dumps(bound.summary(), indent=1))
            return 0
        if args.command == "annotate":
            annotation = SemanticAnnotation.model_validate_json(args.file.read_text())
            with database.unit_of_work() as session:
                index = append_annotation(session, annotation)
            print(
                f"appended {annotation.status.value} as state {index} of {annotation.annotation_id}"
            )
            return 0
        with database.unit_of_work() as session:
            if args.command == "crop":
                capture = add_crop_capture(
                    session, settings.data_dir, args.observation_id, selection=args.selection
                )
                print(capture.model_dump_json(indent=1))
                return 0
            if args.command == "show":
                print(json.dumps(show_observation(session, args.observation_id), indent=1))
                return 0
            run_id = _observation_run(session, args.run_id)
            if args.command == "annotations":
                views = annotation_views(session, run_id, kind=args.kind, status=args.status)
                print(json.dumps(views, indent=1))
                return 0
            if args.command == "list":
                print(json.dumps(list_observations(session, run_id), indent=1))
                return 0
            report = verify(session, settings.data_dir, run_id)
        print(json.dumps(report, indent=1))
        return 0 if report["consistent"] else 1
    finally:
        database.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
