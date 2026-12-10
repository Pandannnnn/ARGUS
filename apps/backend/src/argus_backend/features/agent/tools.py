"""The only things the model can do: read ARGUS context and answer with a proposal or not.

Each tool runs ARGUS's own use-case functions with the agent principal's scopes, in its own
unit of work. Anything else the model asks for is rejected (ADR 0004). Tool results are JSON
strings returned to the model as ``function_call_output``.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from argus_backend.features.fleet.queries import fleet_view
from argus_backend.features.missions.proposals import propose
from argus_backend.features.missions.queries import mission_summaries
from argus_backend.features.missions.zones import CatalogZone, ZoneCatalog
from argus_backend.features.reports.queries import report_views
from argus_backend.features.runs.configuration import run_participants
from argus_backend.features.runs.recording import record_event
from argus_backend.infrastructure.database import Database, lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_backend.infrastructure.settings import Settings
from argus_contracts import MissionProposal, Principal, RoutePattern, Scope
from pydantic import ValidationError

OPEN_MISSION_STATUSES = frozenset({"pending_review", "deferred", "approved", "dispatched"})

_EMPTY = {"type": "object", "properties": {}, "additionalProperties": False}
SURVEY_PARAMETER: dict[str, Any] = {
    "type": "object",
    "description": (
        "Optional. The survey pattern and its settings, only from the zone's survey_patterns: "
        "expanding_square (landmark_id, track_spacing_m, max_legs), perimeter_sweep "
        "(inset_m), sector_search (landmark_id, radius_m) or corridor_scan (corridor_id, "
        "width_m). Omitted settings take the zone's defaults; given ones must lie within its "
        "min..max. Omit survey, or use lawnmower with no settings, to sweep the whole zone."
    ),
    "properties": {
        "pattern": {"type": "string", "enum": [p.value for p in RoutePattern]},
        "landmark_id": {"type": "string", "description": "A landmark_id of the zone"},
        "corridor_id": {"type": "string", "description": "A corridor_id of the zone"},
        "track_spacing_m": {"type": "number"},
        "max_legs": {"type": "integer"},
        "inset_m": {"type": "number"},
        "radius_m": {"type": "number"},
        "width_m": {"type": "number"},
    },
    "required": ["pattern"],
    "additionalProperties": False,
}
TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "get_report",
        "description": "One accepted report of the current run, by report_id.",
        "parameters": {
            "type": "object",
            "properties": {"report_id": {"type": "string", "description": "UUID"}},
            "required": ["report_id"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "list_reports",
        "description": "Every accepted report of the current run, newest published first.",
        "parameters": _EMPTY,
    },
    {
        "type": "function",
        "name": "list_zones",
        "description": (
            "The known search zones: IDs, allowed UAVs, limit caps, route settings and the "
            "survey patterns each permits, with its landmarks, corridors, defaults and bounds."
        ),
        "parameters": _EMPTY,
    },
    {
        "type": "function",
        "name": "get_fleet",
        "description": "Each UAV's availability, freshness, battery and position.",
        "parameters": _EMPTY,
    },
    {
        "type": "function",
        "name": "list_missions",
        "description": "Every mission (all runs) with its status, zone and objective.",
        "parameters": _EMPTY,
    },
    {
        "type": "function",
        "name": "submit_proposal",
        "description": (
            "Propose one zone survey for operator review. It never flies by itself. Cite the "
            "report_ids that justify it. Choose a survey pattern from the zone's "
            "survey_patterns, or omit survey for the zone's lawnmower. ARGUS compiles the "
            "route. Refused proposals return the reason; you may correct once."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "objective": {"type": "string", "maxLength": 500},
                "zone_id": {"type": "string", "description": "A zone_id from list_zones"},
                "uav_id": {"type": "string", "description": "One of the zone's uav_ids"},
                "requested_limits": {
                    "type": "object",
                    "properties": {
                        "min_altitude_m": {"type": "number"},
                        "max_altitude_m": {"type": "number"},
                        "max_speed_m_s": {"type": "number"},
                        "max_duration_sim_s": {"type": "number"},
                    },
                    "required": [
                        "min_altitude_m",
                        "max_altitude_m",
                        "max_speed_m_s",
                        "max_duration_sim_s",
                    ],
                    "additionalProperties": False,
                },
                "source_report_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "rationale": {"type": "string", "maxLength": 2000},
                "survey": SURVEY_PARAMETER,
            },
            "required": [
                "objective",
                "zone_id",
                "uav_id",
                "requested_limits",
                "source_report_ids",
                "rationale",
            ],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "no_proposal",
        "description": "Decide that the reports need no new mission, and say why.",
        "parameters": {
            "type": "object",
            "properties": {"reason": {"type": "string", "maxLength": 2000}},
            "required": ["reason"],
            "additionalProperties": False,
        },
    },
]
TOOL_NAMES = frozenset(tool["name"] for tool in TOOLS)
READ_TOOLS = frozenset({"get_report", "list_reports", "list_zones", "get_fleet", "list_missions"})


@dataclass(frozen=True)
class Outcome:
    """What a tool call means for the analysis."""

    output: str
    """The JSON string returned to the model."""
    decision: str | None = None
    """``proposed`` or ``no_proposal`` ends the analysis; ``refused`` counts a refusal."""
    mission_id: UUID | None = None
    proposal_id: UUID | None = None
    reason: str | None = None


def survey_patterns_summary(entry: CatalogZone) -> dict[str, Any]:
    """What the model may choose for a zone: patterns, references (no coordinates) and bounds."""

    patterns = entry.survey_patterns
    summary: dict[str, Any] = {
        "permitted": [RoutePattern.LAWNMOWER.value],
        "lawnmower": "sweeps the whole zone with its reviewed route; takes no settings",
    }
    if patterns is None:
        return summary
    summary["permitted"] = [p.value for p in patterns.permitted()]
    summary["landmarks"] = [
        {"landmark_id": m.landmark_id, "label": m.label} for m in patterns.landmarks
    ]
    summary["corridors"] = [
        {"corridor_id": c.corridor_id, "label": c.label} for c in patterns.corridors
    ]
    for name in ("expanding_square", "perimeter_sweep", "sector_search", "corridor_scan"):
        block = getattr(patterns, name)
        if block is not None:
            summary[name] = block.model_dump()
    return summary


def _json(value: Any) -> str:
    return json.dumps(value, default=str, sort_keys=True)


def _error(kind: str, detail: str) -> str:
    return _json({"error": kind, "detail": detail})


@dataclass
class Toolbox:
    database: Database
    zones: ZoneCatalog
    settings: Settings
    run_id: UUID
    agent: Principal
    now: datetime

    # --- context ----------------------------------------------------------------------------

    def participants(self) -> frozenset[str] | None:
        """The configured run's participant set; ``None`` (no restriction) for an unconfigured run.

        The model sees only these UAVs: zones list just the participants among their allowed
        UAVs, and the fleet just the participants. Missions still enforces the set itself.
        """

        with self.database.unit_of_work() as session:
            return run_participants(session, self.run_id)

    def reports(self) -> list[dict[str, Any]]:
        with self.database.unit_of_work() as session:
            return [
                view.model_dump(mode="json", exclude={"feed_path", "content_sha256"})
                for view in report_views(session, self.run_id)
            ]

    def zones_summary(self) -> list[dict[str, Any]]:
        participants = self.participants()
        return [
            {
                "zone_id": zone_id,
                "uav_ids": [
                    uav_id
                    for uav_id in entry.uav_ids
                    if participants is None or uav_id in participants
                ],
                "caps": entry.caps.model_dump(),
                "route": {
                    "pattern": entry.route.pattern.value,
                    "altitude_m": entry.route.altitude_m,
                    "cruise_speed_m_s": entry.route.cruise_speed_m_s,
                },
                "survey_patterns": survey_patterns_summary(entry),
                "note": entry.note,
            }
            for zone_id, entry in sorted(self.zones.zones.items())
        ]

    def fleet(self) -> list[dict[str, Any]]:
        with self.database.unit_of_work() as session:
            lock_for_write(session)  # refreshing open executions may write
            board = fleet_view(session, self.now, self.settings)
            participants = run_participants(session, self.run_id)
        return [
            {
                "uav_id": uav.uav_id,
                "availability": uav.availability.value,
                "reasons": uav.reasons,
                "fresh": uav.fresh,
                "battery_pct": uav.battery_pct,
                "position": uav.position.model_dump() if uav.position else None,
            }
            for uav in board.uavs
            if participants is None or uav.uav_id in participants
        ]

    def missions(self, *, open_only: bool = False) -> list[dict[str, Any]]:
        with self.database.unit_of_work() as session:
            lock_for_write(session)
            summaries = mission_summaries(session, self.now, self.settings)
        return [
            summary.model_dump(mode="json")
            for summary in summaries
            if not open_only or summary.status.value in OPEN_MISSION_STATUSES
        ]

    # --- calls ------------------------------------------------------------------------------

    def call(self, name: str, arguments: dict[str, Any]) -> Outcome:
        if name in READ_TOOLS:
            if Scope.CONTEXT_READ not in self.agent.scopes:
                return Outcome(_error("missing_scope", "context:read"))
            return Outcome(self._read(name, arguments))
        if name == "no_proposal":
            reason = str(arguments.get("reason") or "").strip()
            if not reason:
                return Outcome(_error("malformed", "a reason is required"), decision="refused")
            return Outcome(_json({"recorded": True}), decision="no_proposal", reason=reason[:2000])
        if name == "submit_proposal":
            return self._submit(arguments)
        raise KeyError(name)  # the caller rejects unknown tools before calling

    def _read(self, name: str, arguments: dict[str, Any]) -> str:
        if name == "list_reports":
            return _json(self.reports())
        if name == "get_report":
            wanted = str(arguments.get("report_id", ""))
            for report in self.reports():
                if report["report_id"] == wanted:
                    return _json(report)
            return _error("not_found", f"no accepted report {wanted} in this run")
        if name == "list_zones":
            return _json(self.zones_summary())
        if name == "get_fleet":
            return _json(self.fleet())
        return _json(self.missions())

    def _submit(self, arguments: dict[str, Any]) -> Outcome:
        if Scope.MISSION_PROPOSE not in self.agent.scopes:
            return Outcome(_error("missing_scope", "mission:propose"), decision="refused")
        try:
            proposal = MissionProposal.model_validate(
                {
                    "schema_version": 1,
                    "proposal_id": str(uuid4()),
                    "objective": arguments.get("objective"),
                    "zone_id": arguments.get("zone_id"),
                    "eligible_uav_ids": [arguments.get("uav_id")],
                    "requested_task_classes": ["zone_survey"],
                    "requested_limits": arguments.get("requested_limits"),
                    "source_report_ids": arguments.get("source_report_ids"),
                    "rationale": arguments.get("rationale"),
                    "proposed_at": self.now.isoformat(),
                    "survey": arguments.get("survey"),
                }
            )
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:5]
            )
            self._record_refusal(arguments, "malformed", problems)
            return Outcome(_error("malformed", problems), decision="refused", reason=problems)
        try:
            with self.database.unit_of_work() as session:
                lock_for_write(session)
                mission, _ = propose(session, proposal, self.zones, self.agent)
                mission_id = mission.mission_id
        except RejectionError as error:
            detail = f"{error.result.reason.value}: {error.result.detail}"
            self._record_refusal(arguments, error.result.reason.value, error.result.detail)
            return Outcome(
                _error(error.result.reason.value, error.result.detail),
                decision="refused",
                reason=detail,
            )
        return Outcome(
            _json({"mission_id": mission_id, "status": "pending_review"}),
            decision="proposed",
            mission_id=mission_id,
            proposal_id=proposal.proposal_id,
        )

    def _record_refusal(self, arguments: dict[str, Any], reason: str, detail: str) -> None:
        """Record a refused proposal in the run, with the zone and survey choice it named.

        The refusal is also returned to the model and counted on the analysis; nothing is
        created. ``AgentProposalRefused`` keeps every refusal, including a first one the
        model then corrected.
        """

        with self.database.unit_of_work() as session:
            record_event(
                session,
                "AgentProposalRefused",
                run_id=self.run_id,
                principal_id=self.agent.principal_id,
                payload={
                    "reason": reason,
                    "detail": detail,
                    "zone_id": arguments.get("zone_id"),
                    "survey": arguments.get("survey"),
                },
            )
