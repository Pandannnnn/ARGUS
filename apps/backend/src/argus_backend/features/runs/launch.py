"""Launch configuration (M2-CFG02, #97): prepare, verify the running components, recheck at start.

The operator chooses a profile, prepares its launch configuration here, launches the runtime
by hand from the instructions, verifies, then starts the configured run. ARGUS never starts,
stops or supervises a process.

- **Prepare** resolves the profile exactly as a configured run start would and derives what
  the running components must report. ``launch_sha256`` identifies that configuration; a run
  start names it, so a profile or pinned file that changed since preparing is refused.
- **Verify** compares what is actually running with it: the backend's report monitor filters,
  Fleet readiness (fresh telemetry, available), and each participant's runtime report from its
  executor (PX4 namespace, the Gazebo world, and the SLAM adapter's identity: the native tree,
  the hashes of the settings and calibration it loaded, its declared history capability, its
  initialization reference and whether the estimator is producing output). A configuration
  with no SLAM (#190) has no SLAM component: nothing about an adapter is expected or checked.
- **Start** (``POST /api/v1/runs``) runs the same check again under the write lock. Runtime
  reports take the same lock, so a report either arrives before the check (and is checked) or
  after the run started, where a change is recorded as ``RuntimeChanged`` in the run. The
  snapshot is never rewritten; drift stays visible in the run's events and its runtime view.

Missing, stale, unavailable or mismatched evidence is a ``RuntimeProblem`` naming the component
and what to correct. Dispatch keeps its own current-state validation; nothing here grants
flight authority.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any, Literal, NamedTuple
from uuid import UUID

from argus_backend.features.fleet.availability import Availability
from argus_backend.features.fleet.models import UavRuntimeReport
from argus_backend.features.fleet.schemas import RuntimeReport
from argus_backend.features.fleet.snapshot import uav_snapshot
from argus_backend.features.reports.monitor import Monitor
from argus_backend.features.runs.configuration import (
    resolve_for_run,
    run_configuration,
    snapshot_sha256,
)
from argus_backend.features.runs.manifest import build_manifest
from argus_backend.features.runs.recording import active_run, record_event
from argus_backend.infrastructure.auth import require_scope
from argus_backend.infrastructure.database import DbSession, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import Principal, RejectionReason, RejectionResult, Scope, Sha256Digest
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

SLAM_STALE_S = 5.0
"""The adapter republishes its identity every second; older means it stopped."""
NATIVE_STALE_S = 5.0
"""The native estimator writes at least one line per second (its resource line)."""
WORLD_STALE_S = 30.0
"""The executor reads the Gazebo world every 10 s."""
REPORT_FILTERS = ("sources", "zone_ids", "max_age_s", "future_tolerance_s")
"""The report monitor settings that decide which reports are eligible (#96 decision 2)."""
RUNTIME_PARTS = ("executor", "scenario", "slam")
"""What a participant's runtime report carries; compared only once a fresh report arrived."""
NO_SLAM_VEHICLE = "x500_stereo"
"""The simulated vehicle of a run with no SLAM (#190): the calibrated stereo rig the detector
and the depth stage need. With SLAM, the SLAM configuration names it."""

router = APIRouter(prefix="/api/v1/run-profiles", tags=["launch configuration"])
runs_router = APIRouter(prefix="/api/v1/runs", tags=["launch configuration"])
RunManager = Annotated[Principal, Depends(require_scope(Scope.RUN_MANAGE))]
ContextReader = Annotated[Principal, Depends(require_scope(Scope.CONTEXT_READ))]
REFUSALS: dict[int | str, dict[str, Any]] = {
    status: {"model": RejectionResult} for status in (401, 403, 404, 409, 422)
}


class RuntimeProblem(NamedTuple):
    """One reason the running components do not match the prepared configuration.

    ``code`` is ``missing`` (nothing reported), ``stale`` (reported, but too long ago),
    ``unavailable`` (reported, but not usable) or ``mismatch`` (a different identity or
    configuration than the one prepared).
    """

    component: str
    """e.g. ``uav-1.slam``, ``uav-1.scenario``, ``uav-1.fleet``, ``report_monitor``."""
    code: str
    detail: str

    def describe(self) -> str:
        return f"{self.component}: {self.code}: {self.detail}"


@dataclass
class Verification:
    problems: list[RuntimeProblem] = field(default_factory=list)
    observed: dict[str, Any] = field(default_factory=dict)
    """What each component reported, as checked."""
    checked: list[str] = field(default_factory=list)
    """The components actually compared; one whose inputs never arrived is not among them."""

    @property
    def verified(self) -> bool:
        return not self.problems


def launch_sha256(snapshot: dict[str, Any]) -> str:
    """The prepared configuration's identity: the snapshot without its resolution time."""

    return snapshot_sha256({k: v for k, v in snapshot.items() if k != "resolved_at"})


def _namespace(namespace: str) -> str:
    return "/" + namespace.strip("/")


def expected_runtime(snapshot: dict[str, Any]) -> dict[str, Any]:
    """What the running components must report for this resolved configuration.

    With no SLAM (#190) ``slam`` is ``None``, no UAV has an initialization reference topic and
    the vehicle is :data:`NO_SLAM_VEHICLE`.
    """

    slam = snapshot["slam"]
    uavs = {
        p["uav_id"]: {"px4_namespace": _namespace(p["namespace"])} for p in snapshot["participants"]
    }
    expected = {
        "uavs": uavs,
        "world_name": snapshot["scenario"]["world_name"],
        "vehicle": NO_SLAM_VEHICLE,
        "reports": {key: snapshot["reports"][key] for key in REPORT_FILTERS},
        "slam": None,
    }
    if slam is None:
        return expected
    runtime = slam["runtime"]
    files = {pinned["role"]: pinned["sha256"] for pinned in slam["files"]}
    for uav in uavs.values():
        uav["init_reference_topic"] = f"{uav['px4_namespace']}/{runtime['init_reference']}"
    return expected | {
        "vehicle": runtime["vehicle"],
        "slam": {
            "pipeline": runtime["declared_pipeline"],
            "native_tree": runtime["native_tree"],
            "pins_sha256": files["pins"],
            "settings_sha256": runtime["settings_sha256"],
            "calibration_sha256": files["calibration"],
            "historical_corrections": runtime["historical_corrections"],
        },
    }


def runtime_parts(expected: dict[str, Any]) -> tuple[str, ...]:
    """The parts of a runtime report this configuration checks: no ``slam`` without SLAM."""

    return RUNTIME_PARTS if expected["slam"] is not None else RUNTIME_PARTS[:-1]


def has_launch_verification(snapshot: dict[str, Any]) -> bool:
    """Whether a run's snapshot can be checked against what runs (not one from before #97)."""

    return snapshot["slam"] is None or "runtime" in snapshot["slam"]


# --- the checks --------------------------------------------------------------------------------


def check_monitor(expected: dict[str, Any], monitor: Monitor | None) -> Verification:
    """The backend's running report monitor against the profile's report filters."""

    result = Verification(checked=["report_monitor"])
    if monitor is None:
        result.problems.append(
            RuntimeProblem(
                "report_monitor",
                "unavailable",
                "the backend runs no report monitor; start it with ARGUS_REPORT_MONITOR set "
                "to a monitor with the prepared filters",
            )
        )
        return result
    config = monitor.config
    actual = {
        "sources": sorted(config.sources),
        "zone_ids": sorted(config.zone_ids),
        "max_age_s": config.max_age_s,
        "future_tolerance_s": config.future_tolerance_s,
    }
    result.observed = monitor.manifest() | actual
    for key in REPORT_FILTERS:
        wanted = sorted(expected[key]) if isinstance(expected[key], list) else expected[key]
        if actual[key] != wanted:
            result.problems.append(
                RuntimeProblem(
                    "report_monitor",
                    "mismatch",
                    f"{key} is {actual[key]}, the prepared configuration requires {wanted}; "
                    "restart the backend with a monitor that has the prepared filters",
                )
            )
    return result


def check_fleet(session: Session, uav_id: str, now: datetime, stale_after_s: float) -> Verification:
    """Fleet readiness: registered, fresh telemetry, healthy and available."""

    where = f"{uav_id}.fleet"
    result = Verification(checked=[where])
    snapshot = uav_snapshot(session, uav_id, now, stale_after_s)
    if snapshot is None or snapshot.retired:
        result.problems.append(RuntimeProblem(where, "missing", f"{uav_id} is not registered"))
        return result
    assessment = snapshot.assessment
    result.observed = {
        "availability": assessment.availability.value,
        "reasons": list(assessment.reasons),
        "age_s": round(assessment.age_s, 3) if assessment.age_s is not None else None,
        "battery_pct": snapshot.battery_pct,
    }
    if snapshot.received_at is None:
        result.problems.append(
            RuntimeProblem(
                where, "missing", f"no telemetry from {uav_id}; is its executor running?"
            )
        )
    elif not assessment.fresh:
        result.problems.append(
            RuntimeProblem(
                where,
                "stale",
                f"telemetry is {assessment.age_s:.0f} s old (limit {stale_after_s:g} s)",
            )
        )
    elif assessment.availability is not Availability.AVAILABLE:
        result.problems.append(
            RuntimeProblem(
                where,
                "unavailable",
                f"{uav_id} is {assessment.availability.value}: {'; '.join(assessment.reasons)}",
            )
        )
    return result


def _differs(where: str, name: str, actual: Any, wanted: Any) -> RuntimeProblem:
    return RuntimeProblem(
        where, "mismatch", f"{name} is {actual!r}, the prepared configuration requires {wanted!r}"
    )


def check_runtime(
    expected: dict[str, Any],
    uav_id: str,
    row: UavRuntimeReport | None,
    now: datetime,
    stale_after_s: float,
) -> Verification:
    """One participant's runtime report: executor, Gazebo world and (with SLAM) the SLAM
    adapter's identity."""

    result = Verification(checked=[f"{uav_id}.runtime"])
    if row is None:
        result.problems.append(
            RuntimeProblem(
                f"{uav_id}.runtime",
                "missing",
                f"{uav_id}'s executor has reported no runtime identity; launch it against this "
                "backend",
            )
        )
        return result
    report = RuntimeReport.model_validate_json(row.report_json)
    age_s = max(0.0, (now - row.received_at).total_seconds())
    result.observed = {
        "received_at": row.received_at.isoformat(),
        "age_s": round(age_s, 3),
        "report": report.model_dump(mode="json"),
    }
    if age_s > stale_after_s:
        result.problems.append(
            RuntimeProblem(
                f"{uav_id}.runtime",
                "stale",
                f"the last runtime report is {age_s:.0f} s old (limit {stale_after_s:g} s); "
                "is the executor running?",
            )
        )
        return result
    result.checked += [f"{uav_id}.{part}" for part in runtime_parts(expected)]
    uav = expected["uavs"][uav_id]
    if report.px4_namespace.rstrip("/") != uav["px4_namespace"]:
        result.problems.append(
            _differs(
                f"{uav_id}.executor",
                "the PX4 namespace",
                report.px4_namespace,
                uav["px4_namespace"],
            )
        )

    world, where = report.world, f"{uav_id}.scenario"
    if world.age_s is None:
        detail = "the executor has not read the Gazebo world yet"
        if world.error:
            detail += f" ({world.error})"
        result.problems.append(RuntimeProblem(where, "unavailable", detail))
    elif world.age_s + age_s > WORLD_STALE_S:
        detail = f"the Gazebo world was last read {world.age_s + age_s:.0f} s ago"
        if world.error:
            detail += f" ({world.error})"
        result.problems.append(RuntimeProblem(where, "stale", detail))
    elif world.names != [expected["world_name"]]:
        served = ", ".join(world.names) or "no world"
        result.problems.append(
            RuntimeProblem(
                where,
                "mismatch",
                f"Gazebo serves {served}; the prepared scenario is {expected['world_name']} "
                f"(vehicle {expected['vehicle']})",
            )
        )

    if expected["slam"] is None:
        return result  # no SLAM selected: an adapter that runs anyway is not checked
    slam, where = report.slam, f"{uav_id}.slam"
    if slam is None:
        result.problems.append(
            RuntimeProblem(
                where, "missing", "no SLAM adapter identity received; launch the SLAM adapter"
            )
        )
        return result
    if slam.received_age_s + age_s > SLAM_STALE_S:
        result.problems.append(
            RuntimeProblem(
                where,
                "stale",
                f"the SLAM adapter's identity is {slam.received_age_s + age_s:.0f} s old; "
                "is the adapter running?",
            )
        )
        return result
    wanted = expected["slam"]
    for name, actual, required in (
        ("uav_id", slam.uav_id, uav_id),
        ("pipeline", slam.pipeline, wanted["pipeline"]),
        ("native_tree", slam.native_tree, wanted["native_tree"]),
        ("pins_sha256", slam.pins_sha256, wanted["pins_sha256"]),
        ("settings_sha256", slam.settings_sha256, wanted["settings_sha256"]),
        ("calibration_sha256", slam.calibration_sha256, wanted["calibration_sha256"]),
        (
            "historical_corrections",
            slam.capabilities.get("historical_corrections"),
            wanted["historical_corrections"],
        ),
        ("init_reference_topic", slam.init_reference_topic, uav["init_reference_topic"]),
    ):
        if actual != required:
            result.problems.append(_differs(where, name, actual, required))
    if slam.native_age_s is None:
        result.problems.append(
            RuntimeProblem(where, "unavailable", "the native estimator has produced no output yet")
        )
    elif slam.native_age_s + slam.received_age_s + age_s > NATIVE_STALE_S:
        result.problems.append(
            RuntimeProblem(
                where,
                "stale",
                f"no output from the native estimator for {slam.native_age_s:.0f} s; "
                "is the ORB-SLAM3 node running?",
            )
        )
    return result


def verify(
    session: Session,
    snapshot: dict[str, Any],
    state: Any,
    now: datetime,
    *,
    readiness: bool = True,
) -> Verification:
    """Every component of a resolved configuration against what is running now.

    ``readiness=False`` leaves out Fleet availability: during a run a busy UAV is not drift.
    """

    expected = expected_runtime(snapshot)
    stale_after_s = state.settings.telemetry_stale_s
    result = Verification(
        observed={
            "backend": build_manifest(state.settings) | {"zone_catalog": state.zones.digest},
            "uavs": {},
        }
    )
    monitor = check_monitor(expected["reports"], getattr(state, "report_monitor", None))
    result.problems += monitor.problems
    result.checked += monitor.checked
    result.observed["report_monitor"] = monitor.observed
    for uav_id in expected["uavs"]:
        fleet = check_fleet(session, uav_id, now, stale_after_s) if readiness else Verification()
        runtime = check_runtime(
            expected, uav_id, session.get(UavRuntimeReport, uav_id), now, stale_after_s
        )
        result.problems += fleet.problems + runtime.problems
        result.checked += fleet.checked + runtime.checked
        result.observed["uavs"][uav_id] = {"fleet": fleet.observed, "runtime": runtime.observed}
    return result


def drift_signature(check: Verification, row: UavRuntimeReport, expected: dict[str, Any]) -> str:
    """What changes are logged by: the problems and the process instances that reported.

    A mismatch counts with its detail (which configuration); any other problem by its
    component and code only, so a growing age is not logged again with every report. With no
    SLAM selected, an adapter's instance is not part of it.
    """

    report = RuntimeReport.model_validate_json(row.report_json)
    slam_instance = report.slam.instance_id if report.slam else None
    return json.dumps(
        {
            "problems": sorted(
                problem.describe()
                if problem.code == "mismatch"
                else f"{problem.component}: {problem.code}"
                for problem in check.problems
            ),
            "executor_instance_id": str(report.executor_instance_id),
            "slam_instance_id": slam_instance if expected["slam"] is not None else None,
        },
        sort_keys=True,
    )


def mark_verified(session: Session, snapshot: dict[str, Any], now: datetime, stale_s: float):
    """At a configured run start: the verified state is the baseline later drift is logged from."""

    expected = expected_runtime(snapshot)
    for uav_id in expected["uavs"]:
        row = session.get(UavRuntimeReport, uav_id)
        if row is not None:
            row.drift_json = drift_signature(
                check_runtime(expected, uav_id, row, now, stale_s), row, expected
            )


def record_runtime_change(
    session: Session, row: UavRuntimeReport, now: datetime, stale_after_s: float
) -> None:
    """A participant's new runtime report during a configured run: log any change of state.

    The snapshot is never rewritten; a restart, another loaded configuration or lost liveness
    is appended to the run as ``RuntimeChanged`` (once per change), visible in its export.
    """

    run = active_run(session)
    record = run_configuration(session, run.run_id) if run is not None else None
    snapshot = json.loads(record.configuration_json) if record is not None else None
    if snapshot is None or not has_launch_verification(snapshot):
        row.drift_json = None  # no configured run (or one from before #97) to compare with
        return
    expected = expected_runtime(snapshot)
    if row.uav_id not in expected["uavs"]:
        row.drift_json = None
        return
    check = check_runtime(expected, row.uav_id, row, now, stale_after_s)
    signature = drift_signature(check, row, expected)
    if signature == row.drift_json:
        return
    row.drift_json = signature
    changed = json.loads(signature)
    record_event(
        session,
        "RuntimeChanged",
        run_id=run.run_id,
        payload={
            "uav_id": row.uav_id,
            "matches": check.verified,
            "problems": [problem._asdict() for problem in check.problems],
            "executor_instance_id": changed["executor_instance_id"],
            "slam_instance_id": changed["slam_instance_id"],
        },
    )


# --- launch instructions -----------------------------------------------------------------------


def instructions(snapshot: dict[str, Any], api_url: str) -> list[dict[str, Any]]:
    """Manual launch steps for this configuration. ARGUS runs none of them."""

    expected = expected_runtime(snapshot)
    scenario, reports = snapshot["scenario"], snapshot["reports"]
    scene_dir = f"data/scenes/{scenario['scene_id']}/{scenario['variant']}"
    steps: list[dict[str, Any]] = [
        {
            "component": "scenario",
            "action": f"Generate the flood scene's worlds if {scene_dir}/"
            f"{scenario['world_name']}.sdf does not exist yet.",
            "command": f"python3 simulation/scripts/generate_flood_scene.py "
            f"{scenario['config_path']}",
        },
        {
            "component": "report_monitor",
            "action": "Run this backend with a report monitor that has exactly these filters "
            "(ARGUS_REPORT_MONITOR=<a file with this content>). Changing them needs a backend "
            "restart.",
            "config": {
                "feed_path": reports["feed_path"],
                "poll_interval_s": reports["poll_interval_s"],
                **{key: reports[key] for key in REPORT_FILTERS},
            },
        },
    ]
    for uav_id, uav in expected["uavs"].items():
        steps.append(
            {
                "component": f"{uav_id}.px4_executor",
                "action": f"Start PX4 SITL, Gazebo and the executor for {uav_id} "
                f"(namespace {uav['px4_namespace']}) against this backend, in a new run "
                "directory <R>. Leave it running.",
                "command": f"ARGUS_VEHICLE={expected['vehicle']} ARGUS_GZ_WORLDS_DIR={scene_dir} "
                f"PX4_GZ_WORLD={scenario['world_name']} ARGUS_EXTERNAL_BACKEND={api_url} "
                f"ARGUS_EXECUTOR_KEY=<{uav_id} executor token> "
                f"ARGUS_EXECUTOR_DIR=<R>/executor ARGUS_RUN_DIR=<R> "
                "bash simulation/scripts/sitl_executor.sh external",
            }
        )
        if expected["slam"] is None:
            continue  # no SLAM selected: no ORB-SLAM3 step (#190)
        steps.append(
            {
                "component": f"{uav_id}.slam",
                "action": f"Start the ORB-SLAM3 node and adapter beside {uav_id}'s stack, from "
                "a checkout whose pinned files match, with no tuning overrides (ORB01_SET "
                "unset). Stop it with `touch <out>/stop`.",
                "command": "experiments/slam/orbslam3/scripts/run_adapter.sh live <name> "
                "--px4-run <R>",
            }
        )
    steps.append(
        {
            "component": "verification",
            "action": "Verify, then start the configured run with this launch_sha256. The "
            "start checks everything again.",
            "command": f"POST /api/v1/run-profiles/{snapshot['profile']['profile_id']}"
            "/launch-verification, then POST /api/v1/runs",
        }
    )
    return steps


# --- HTTP --------------------------------------------------------------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PrepareRequest(_Model):
    expected_revision: Annotated[int, Field(ge=1)] | None = None
    """The profile revision the operator chose; a different current revision is refused."""


class VerifyRequest(_Model):
    expected_revision: Annotated[int, Field(ge=1)] | None = None
    launch_sha256: Sha256Digest
    """From the prepared launch configuration."""


class RuntimeProblemView(_Model):
    component: str
    code: str
    """``missing``, ``stale``, ``unavailable`` or ``mismatch``."""
    detail: str


class ComponentStatusView(_Model):
    component: str
    status: Literal["ok", "missing", "stale", "unavailable", "mismatch", "not_checked"]
    """``ok`` when compared without a problem; otherwise the first problem's code, or
    ``not_checked`` while the report it is read from has not arrived."""
    problems: list[RuntimeProblemView]
    """Every problem of this component, each with what to correct."""
    waiting_for: str | None = None
    """For ``not_checked``: the component whose report it waits for."""


class PreparedLaunchView(_Model):
    profile_id: UUID
    profile_revision: int
    launch_sha256: str
    prepared_at: datetime
    configuration: dict[str, Any]
    """The resolved configuration a run started now would keep."""
    expected_runtime: dict[str, Any]
    """What the running components must report."""
    instructions: list[dict[str, Any]]
    """Manual launch steps; ARGUS launches nothing."""


class LaunchVerificationView(_Model):
    profile_id: UUID
    profile_revision: int
    launch_sha256: str
    checked_at: datetime
    verified: bool
    """True when nothing is missing, stale, unavailable or mismatched. The run start checks
    again; this answer is not a reservation."""
    problems: list[RuntimeProblemView]
    components: list[ComponentStatusView]
    """Every component of the prepared configuration in checking order, with its status
    (the readiness checklist)."""
    observed: dict[str, Any]
    """What each component reported."""


class RunRuntimeView(_Model):
    run_id: UUID
    checked_at: datetime
    matches: bool
    """Whether the running components still match the run's fixed configuration."""
    problems: list[RuntimeProblemView]
    observed: dict[str, Any]


def _views(problems: list[RuntimeProblem]) -> list[RuntimeProblemView]:
    return [RuntimeProblemView(**problem._asdict()) for problem in problems]


def component_statuses(expected: dict[str, Any], result: Verification) -> list[ComponentStatusView]:
    """One status per component: the configuration, the report monitor, then each participant."""

    order = ["configuration", "report_monitor"]
    for uav_id in expected["uavs"]:
        order += [f"{uav_id}.{part}" for part in ("fleet", "runtime", *runtime_parts(expected))]
    checked = {"configuration", *result.checked}
    statuses = []
    for component in order:
        problems = [problem for problem in result.problems if problem.component == component]
        if problems:
            status = problems[0].code
        elif component in checked:
            status = "ok"
        else:
            status = "not_checked"
        statuses.append(
            ComponentStatusView(
                component=component,
                status=status,
                problems=_views(problems),
                waiting_for=f"{component.split('.')[0]}.runtime"
                if status == "not_checked"
                else None,
            )
        )
    return statuses


@router.post(
    "/{profile_id}/launch-configuration",
    response_model=PreparedLaunchView,
    responses=REFUSALS,
)
def prepare_launch(
    profile_id: UUID,
    body: PrepareRequest,
    request: Request,
    session: DbSession,
    _: RunManager,
) -> PreparedLaunchView:
    """Resolve the profile and return its launch configuration and manual instructions.

    Stores nothing and starts nothing; the same profile revision and pinned files always give
    the same ``launch_sha256``.
    """

    state = request.app.state
    now = state.clock()
    snapshot = resolve_for_run(
        session, profile_id, body.expected_revision, state.settings, state.zones, now
    )
    api_url = str(request.base_url).rstrip("/")
    return PreparedLaunchView(
        profile_id=profile_id,
        profile_revision=snapshot["profile"]["revision"],
        launch_sha256=launch_sha256(snapshot),
        prepared_at=now,
        configuration=snapshot,
        expected_runtime=expected_runtime(snapshot),
        instructions=instructions(snapshot, api_url),
    )


@router.post(
    "/{profile_id}/launch-verification",
    response_model=LaunchVerificationView,
    responses=REFUSALS,
)
def verify_launch(
    profile_id: UUID,
    body: VerifyRequest,
    request: Request,
    session: DbSession,
    _: RunManager,
) -> LaunchVerificationView:
    """Check the running components against the prepared configuration (writes nothing)."""

    state = request.app.state
    now = state.clock()
    snapshot = resolve_for_run(
        session, profile_id, body.expected_revision, state.settings, state.zones, now
    )
    result = verify(session, snapshot, state, now)
    actual = launch_sha256(snapshot)
    if actual != body.launch_sha256:
        result.problems.insert(0, prepared_changed(body.launch_sha256, actual))
    return LaunchVerificationView(
        profile_id=profile_id,
        profile_revision=snapshot["profile"]["revision"],
        launch_sha256=actual,
        checked_at=now,
        verified=result.verified,
        problems=_views(result.problems),
        components=component_statuses(expected_runtime(snapshot), result),
        observed=result.observed,
    )


def prepared_changed(prepared: str, actual: str) -> RuntimeProblem:
    return RuntimeProblem(
        "configuration",
        "mismatch",
        f"the profile now resolves to {actual}, not the prepared {prepared}; prepare again, "
        "relaunch from the new instructions and verify",
    )


def require_launch(
    session: Session, snapshot: dict[str, Any], prepared: str | None, state: Any, now: datetime
) -> Verification:
    """The run-start recheck: refuse unless the prepared configuration is what is running.

    Call with the write lock held, so no runtime report lands between this check and the run.
    """

    if prepared is None:
        raise RejectionError(
            409,
            RejectionReason.NOT_READY,
            "a configured run needs a prepared launch configuration: prepare it, launch the "
            "runtime, verify, then start with its launch_sha256",
        )
    actual = launch_sha256(snapshot)
    if actual != prepared:
        raise RejectionError(
            409, RejectionReason.HASH_MISMATCH, prepared_changed(prepared, actual).detail
        )
    result = verify(session, snapshot, state, now)
    if not result.verified:
        detail = "the running components do not match the prepared configuration: " + "; ".join(
            problem.describe() for problem in result.problems
        )
        raise RejectionError(
            409, RejectionReason.NOT_READY, detail if len(detail) <= 500 else detail[:497] + "..."
        )
    return result


@runs_router.get("/{run_id}/runtime", response_model=RunRuntimeView, responses=REFUSALS)
def read_run_runtime(
    run_id: UUID, request: Request, session: DbSession, _: ContextReader
) -> RunRuntimeView:
    """The running components now against a configured run's fixed configuration (drift view)."""

    lock_for_write(session)  # a consistent read against concurrent runtime reports
    record = run_configuration(session, run_id)
    if record is None:
        raise RejectionError(
            404, RejectionReason.NOT_FOUND, f"run {run_id} is not a configured run"
        )
    snapshot = json.loads(record.configuration_json)
    if not has_launch_verification(snapshot):
        raise RejectionError(
            404, RejectionReason.NOT_FOUND, f"run {run_id} predates launch verification"
        )
    state = request.app.state
    now = state.clock()
    result = verify(session, snapshot, state, now, readiness=False)
    return RunRuntimeView(
        run_id=run_id,
        checked_at=now,
        matches=result.verified,
        problems=_views(result.problems),
        observed=result.observed,
    )
