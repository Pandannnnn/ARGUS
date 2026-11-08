"""OpenClaw analyses: new reports in, a proposal (or a recorded decision not to) out.

Automatic: once accepted reports have been quiet for ``agent_settle_s``, the batch of
unanalyzed reports is analyzed. Manual: an operator request skips the wait. One analysis runs
at a time. Each analysis is a bounded tool loop (``agent_max_turns`` model turns within
``agent_timeout_s``); every request and response is a ``ModelExchange`` in the run. Every
failure is non-executable: it ends the analysis, creates nothing and leaves its reports for
the next analysis. Nothing here can approve, dispatch or reach PX4.
"""

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from argus_backend.features.agent.models import AgentAnalysis, AnalysisStatus, AnalysisTrigger
from argus_backend.features.agent.toolcheck import (
    CHECK_TIMEOUT_S,
    RECHECK_AFTER_S,
    ToolCheck,
    check_tools,
)
from argus_backend.features.agent.tools import TOOL_NAMES, TOOLS, Toolbox
from argus_backend.features.reports.models import Report
from argus_backend.features.runs.recording import active_run, record_event, record_model_exchange
from argus_backend.infrastructure.database import Database, lock_for_write
from argus_backend.infrastructure.settings import REPOSITORY_ROOT, Settings
from argus_backend.integrations.openclaw import ProviderError, ResponsesClient
from argus_contracts import PrincipalKind
from sqlalchemy import select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

INSTRUCTIONS_PATH = REPOSITORY_ROOT / "config" / "openclaw" / "argus-instructions.md"
MAX_REFUSED_PROPOSALS = 2
"""The first refused proposal is returned to the model to correct; the second ends it."""
CLAIMED = (AnalysisStatus.RUNNING, AnalysisStatus.PROPOSED, AnalysisStatus.NO_PROPOSAL)
"""Reports in these analyses are taken; reports of failed analyses carry forward."""
EVENT_TYPES = {
    AnalysisStatus.PROPOSED: "AgentProposed",
    AnalysisStatus.NO_PROPOSAL: "AgentNoProposal",
    AnalysisStatus.FAILED: "AgentAnalysisFailed",
}


@dataclass(frozen=True)
class AgentConfig:
    client: ResponsesClient
    principal_id: UUID
    instructions: str

    @property
    def instructions_sha256(self) -> str:
        return "sha256:" + hashlib.sha256(self.instructions.encode()).hexdigest()


def load_instructions() -> str:
    return INSTRUCTIONS_PATH.read_text(encoding="utf-8")


def pending_reports(session: Session, run_id: UUID) -> list[Report]:
    """Accepted reports of the run that no running or finished (non-failed) analysis took."""

    taken: set[str] = set()
    for (report_ids,) in session.execute(
        select(AgentAnalysis.report_ids_json).where(
            AgentAnalysis.run_id == run_id, AgentAnalysis.status.in_(CLAIMED)
        )
    ):
        taken.update(json.loads(report_ids))
    reports = session.scalars(
        select(Report).where(Report.run_id == run_id).order_by(Report.ingested_at)
    )
    return [report for report in reports if str(report.report_id) not in taken]


def offered_reports(session: Session, run_id: UUID) -> set[str]:
    """Report IDs that any analysis of the run was ever given, including failed ones."""

    offered: set[str] = set()
    for (report_ids,) in session.execute(
        select(AgentAnalysis.report_ids_json).where(AgentAnalysis.run_id == run_id)
    ):
        offered.update(json.loads(report_ids))
    return offered


def recover_interrupted(database: Database, now: datetime) -> None:
    """At startup, an analysis still ``running`` was cut off by a restart: fail it."""

    with database.unit_of_work() as session:
        for analysis in session.scalars(
            select(AgentAnalysis).where(AgentAnalysis.status == AnalysisStatus.RUNNING)
        ):
            _close(
                session, analysis, AnalysisStatus.FAILED, now, "interrupted", "backend restarted"
            )


def _close(
    session: Session,
    analysis: AgentAnalysis,
    status: AnalysisStatus,
    now: datetime,
    failure_kind: str | None = None,
    reason: str | None = None,
) -> None:
    analysis.status = status
    analysis.failure_kind = failure_kind
    analysis.reason = reason
    analysis.finished_at = now
    record_event(
        session,
        EVENT_TYPES[status],
        run_id=analysis.run_id,
        proposal_id=analysis.proposal_id,
        mission_id=analysis.mission_id,
        payload={
            "analysis_id": str(analysis.analysis_id),
            "trigger": analysis.trigger.value,
            "report_ids": json.loads(analysis.report_ids_json),
            "failure_kind": failure_kind,
            "reason": reason,
            "turns": analysis.turns,
            "refused_proposals": analysis.refused_proposals,
            "model": analysis.model,
        },
    )


class Finished(Exception):
    """Ends the tool loop with a final status."""

    def __init__(
        self,
        status: AnalysisStatus,
        failure_kind: str | None = None,
        reason: str | None = None,
        mission_id: UUID | None = None,
        proposal_id: UUID | None = None,
    ) -> None:
        super().__init__(reason or status.value)
        self.status = status
        self.failure_kind = failure_kind
        self.reason = reason
        self.mission_id = mission_id
        self.proposal_id = proposal_id


def _fail(kind: str, reason: str) -> Finished:
    return Finished(AnalysisStatus.FAILED, kind, reason[:2000])


class AgentRunner:
    """Owns the single-flight analysis. ``tick`` runs at most one analysis, synchronously."""

    def __init__(self, state: Any, config: AgentConfig) -> None:
        self.state = state  # app.state: database, zones, settings, authenticator, clock
        self.config = config
        self._lock = threading.Lock()
        self._manual = threading.Event()
        self.tool_check: ToolCheck | None = None
        """The latest tool passthrough check (shown in the agent status)."""

    @property
    def busy(self) -> bool:
        return self._lock.locked()

    def request_manual(self) -> None:
        self._manual.set()

    def pending(self) -> list[str]:
        """Report IDs the next analysis would take (empty without an active run)."""

        with self.state.database.unit_of_work() as session:
            run = active_run(session)
            return [str(r.report_id) for r in pending_reports(session, run.run_id)] if run else []

    def tick(self, now: datetime) -> UUID | None:
        if not self._lock.acquire(blocking=False):
            return None
        try:
            started = self._begin(now)
            if started is None:
                return None
            analysis_id, run_id, report_ids = started
            try:
                self._analyze(analysis_id, run_id, report_ids, now)
            except Exception as error:  # noqa: BLE001 - never leave an analysis running
                logger.exception("agent analysis %s crashed", analysis_id)
                self._finish(analysis_id, _fail("internal_error", repr(error)))
            return analysis_id
        finally:
            self._lock.release()

    def _begin(self, now: datetime) -> tuple[UUID, UUID, list[str]] | None:
        settings: Settings = self.state.settings
        with self.state.database.unit_of_work() as session:
            lock_for_write(session)
            run = active_run(session)
            reports = pending_reports(session, run.run_id) if run else []
            manual = self._manual.is_set()
            if not reports:
                self._manual.clear()
                return None
            if not manual:
                # Automatic analyses need a report no analysis has seen yet: reports of a failed
                # analysis carry forward, but are not retried on their own (no automatic retry;
                # they join the next new batch or a manual request).
                offered = offered_reports(session, run.run_id)
                fresh = [r for r in reports if str(r.report_id) not in offered]
                if not fresh:
                    return None
                newest = max(report.ingested_at for report in fresh)
                if now - newest < timedelta(seconds=settings.agent_settle_s):
                    return None  # wait for the burst to settle
            self._manual.clear()
            report_ids = [str(report.report_id) for report in reports]
            analysis = AgentAnalysis(
                analysis_id=uuid4(),
                run_id=run.run_id,
                trigger=AnalysisTrigger.MANUAL if manual else AnalysisTrigger.AUTOMATIC,
                status=AnalysisStatus.RUNNING,
                report_ids_json=json.dumps(report_ids),
                model=self.config.client.model,
                instructions_sha256=self.config.instructions_sha256,
                turns=0,
                refused_proposals=0,
                started_at=now,
            )
            session.add(analysis)
            record_event(
                session,
                "AgentAnalysisStarted",
                run_id=run.run_id,
                payload={
                    "analysis_id": str(analysis.analysis_id),
                    "trigger": analysis.trigger.value,
                    "report_ids": report_ids,
                    "model": analysis.model,
                    "instructions_sha256": analysis.instructions_sha256,
                },
            )
            return analysis.analysis_id, run.run_id, report_ids

    def _finish(self, analysis_id: UUID, result: Finished) -> None:
        with self.state.database.unit_of_work() as session:
            lock_for_write(session)
            analysis = session.get(AgentAnalysis, analysis_id)
            analysis.mission_id = result.mission_id
            analysis.proposal_id = result.proposal_id
            _close(
                session,
                analysis,
                result.status,
                self.state.clock(),
                result.failure_kind,
                result.reason,
            )

    def _progress(self, analysis_id: UUID, turns: int, refused: int) -> None:
        with self.state.database.unit_of_work() as session:
            analysis = session.get(AgentAnalysis, analysis_id)
            analysis.turns, analysis.refused_proposals = turns, refused

    def _record(self, run_id: UUID, body, response, error, started_at, elapsed_s) -> None:
        with self.state.database.unit_of_work() as session:
            record_model_exchange(
                session,
                provider="openclaw",
                model=self.config.client.model,
                request=body,
                response=response,
                error=error,
                started_at=started_at,
                duration_wall_ms=round(elapsed_s * 1000, 1),
                run_id=run_id,
            )

    def _analyze(self, analysis_id: UUID, run_id: UUID, report_ids: list[str], now: datetime):
        try:
            self._loop(analysis_id, run_id, report_ids, now)
        except Finished as result:
            if result.failure_kind == "no_tool_call":
                self.tool_check = None  # re-verify passthrough before the next analysis
            self._finish(analysis_id, result)

    def _verified_tools(self, run_id: UUID, timeout_s: float) -> ToolCheck:
        """Reuse a recent passing check; otherwise run (and record) a new one."""

        check = self.tool_check
        fresh = check is not None and (
            (datetime.now(UTC) - check.checked_at).total_seconds() < RECHECK_AFTER_S
        )
        if check is not None and check.ok and fresh:
            return check
        check = check_tools(self.config.client, max(0.1, min(CHECK_TIMEOUT_S, timeout_s)))
        self.tool_check = check
        self._record(
            run_id, check.body, check.response, check.error, check.checked_at, check.elapsed_s
        )
        return check

    def _loop(self, analysis_id: UUID, run_id: UUID, report_ids: list[str], now: datetime):
        settings: Settings = self.state.settings
        agent = self.state.authenticator.principal(self.config.principal_id)
        if agent is None or agent.kind is not PrincipalKind.AGENT:
            raise _fail(
                "configuration",
                "the configured agent principal is missing, revoked or not an agent",
            )
        # The tool check counts against the analysis time limit (Q6: 120 s per analysis).
        deadline = time.monotonic() + settings.agent_timeout_s
        check = self._verified_tools(run_id, deadline - time.monotonic())
        if not check.ok:
            # Fail fast and say why: an analysis without tools can only answer in text.
            if check.error_kind == "timeout":
                kind = "timeout"
            elif check.error:
                kind = "provider_error"
            else:
                kind = "tools_not_forwarded"
            raise _fail(kind, check.detail)
        tools = Toolbox(self.state.database, self.state.zones, settings, run_id, agent, now)
        batch = [report for report in tools.reports() if report["report_id"] in report_ids]
        context = {
            "new_reports": batch,
            "zones": tools.zones_summary(),
            "fleet": tools.fleet(),
            "open_missions": tools.missions(open_only=True),
            "now": now.isoformat(),
        }
        items: list[dict[str, Any]] = [
            {
                "type": "message",
                "role": "user",
                "content": (
                    "New accepted reports arrived. Decide whether they justify a zone survey. "
                    "Answer with exactly one submit_proposal or no_proposal call.\n\n"
                    "ARGUS context (JSON):\n" + json.dumps(context, sort_keys=True, default=str)
                ),
            }
        ]
        refused = 0
        for turn in range(1, settings.agent_max_turns + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _fail("timeout", f"no decision within {settings.agent_timeout_s:g} s")
            body = {
                "instructions": self.config.instructions,
                "input": items,
                "tools": TOOLS,
                "tool_choice": "auto",
                "stream": False,
            }
            started_at, clock_start = datetime.now(UTC), time.monotonic()
            try:
                response = self.config.client.respond(body, remaining)
            except ProviderError as error:
                self._record(
                    run_id, body, None, str(error), started_at, time.monotonic() - clock_start
                )
                self._progress(analysis_id, turn, refused)
                kind = "timeout" if error.kind == "timeout" else "provider_error"
                raise _fail(kind, str(error)) from error
            self._record(run_id, body, response, None, started_at, time.monotonic() - clock_start)
            self._progress(analysis_id, turn, refused)
            calls = self._calls(response)
            items.extend(response["output"])
            for call in calls:
                name, call_id = call.get("name"), call.get("call_id")
                if name not in TOOL_NAMES:
                    # Rejected and recorded: the model has only ARGUS's tools (ADR 0004).
                    raise _fail(
                        "unknown_tool", f"the model asked for a tool ARGUS does not offer: {name!r}"
                    )
                try:
                    arguments = json.loads(call.get("arguments") or "{}")
                except ValueError as error:
                    raise _fail("malformed", f"{name} arguments are not JSON") from error
                if not isinstance(arguments, dict):
                    raise _fail("malformed", f"{name} arguments are not a JSON object")
                outcome = tools.call(name, arguments)
                items.append(
                    {"type": "function_call_output", "call_id": call_id, "output": outcome.output}
                )
                if outcome.decision == "proposed":
                    raise Finished(
                        AnalysisStatus.PROPOSED,
                        mission_id=outcome.mission_id,
                        proposal_id=outcome.proposal_id,
                    )
                if outcome.decision == "no_proposal":
                    raise Finished(AnalysisStatus.NO_PROPOSAL, reason=outcome.reason)
                if outcome.decision == "refused":
                    refused += 1
                    self._progress(analysis_id, turn, refused)
                    if refused >= MAX_REFUSED_PROPOSALS:
                        raise _fail("invalid_proposal", outcome.reason or "refused twice")
        raise _fail("too_many_turns", f"no decision within {settings.agent_max_turns} model turns")

    @staticmethod
    def _calls(response: dict[str, Any]) -> list[dict[str, Any]]:
        status = response.get("status")
        output = response.get("output")
        if status == "failed":
            raise _fail(
                "provider_error", f"response failed: {json.dumps(response.get('error'))[:500]}"
            )
        if status not in (None, "completed") or not isinstance(output, list):
            raise _fail("malformed", f"unusable response (status {status!r})")
        calls = [
            item
            for item in output
            if isinstance(item, dict) and item.get("type") == "function_call"
        ]
        if calls:
            return calls
        texts, refusals = [], []
        for item in output:
            parts = item.get("content") if isinstance(item, dict) else None
            for part in parts if isinstance(parts, list) else []:
                if isinstance(part, dict) and part.get("type") == "refusal":
                    refusals.append(str(part.get("refusal", "")))
                elif isinstance(part, dict) and part.get("type") == "output_text":
                    texts.append(str(part.get("text", "")))
        if refusals:
            raise _fail("refusal", " ".join(refusals))
        raise _fail("no_tool_call", "answered without a tool call: " + " ".join(texts)[:1500])


async def run_agent(app: Any, runner: AgentRunner) -> None:
    """Check for settled reports (or a manual request) every ``agent_poll_s``."""

    import asyncio

    while True:
        await asyncio.sleep(app.state.settings.agent_poll_s)
        try:
            await asyncio.to_thread(runner.tick, app.state.clock())
        except Exception:  # noqa: BLE001 - logged; the next check retries
            logger.exception("agent check failed")
