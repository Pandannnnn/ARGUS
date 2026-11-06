"""Scheduled ingestion of the controlled report feed into the active run.

``poll_once`` is deterministic for a given feed, database and ``now``: tests call it with a
test clock, and the backend calls it every ``poll_interval_s`` from a background task. It
never creates a mission or task; reports only become missions through a proposal.
"""

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import uuid4

from argus_backend.features.missions.zones import ZoneCatalog
from argus_backend.features.reports.models import Report, ReportFeedHealth, ReportRejection
from argus_backend.features.reports.monitor import Monitor
from argus_backend.features.reports.normalize import (
    NotYet,
    Rejected,
    RejectionCode,
    check,
    parse,
)
from argus_backend.features.runs.recording import active_run, record_event
from argus_backend.infrastructure.database import Database, lock_for_write
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PollResult:
    status: Literal["idle", "polled", "feed_failed"]
    accepted: int = 0
    rejected: int = 0
    not_yet: int = 0


def _sha256(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def _read(monitor: Monitor) -> bytes | str:
    path = monitor.config.resolved_feed()
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return f"feed file not found: {path}"
    except OSError as error:
        return f"cannot read feed {path}: {error.strerror or error}"


def poll_once(
    database: Database, monitor: Monitor, zones: ZoneCatalog, now: datetime
) -> PollResult:
    content = _read(monitor)
    with database.unit_of_work() as session:
        lock_for_write(session)
        run = active_run(session)
        if run is None:
            return PollResult("idle")
        if isinstance(content, str):
            _feed_failed(session, run.run_id, monitor, content, now)
            return PollResult("feed_failed")
        _feed_ok(session, run.run_id, monitor)
        return _ingest(session, run.run_id, monitor, zones, content, now)


def _feed_failed(session: Session, run_id, monitor: Monitor, error: str, now: datetime) -> None:
    health = session.get(ReportFeedHealth, run_id)
    if health is not None and health.error == error:
        return  # the same outage: already recorded
    if health is None:
        health = ReportFeedHealth(run_id=run_id)
        session.add(health)
    health.error, health.since = error, health.since or now
    record_event(
        session,
        "ReportFeedFailed",
        run_id=run_id,
        payload={"feed_path": str(monitor.config.resolved_feed()), "error": error},
    )


def _feed_ok(session: Session, run_id, monitor: Monitor) -> None:
    health = session.get(ReportFeedHealth, run_id)
    if health is None or health.error is None:
        return
    record_event(
        session,
        "ReportFeedRecovered",
        run_id=run_id,
        payload={
            "feed_path": str(monitor.config.resolved_feed()),
            "error": health.error,
            "failed_since": health.since.isoformat() if health.since else None,
        },
    )
    health.error, health.since = None, None


def _ingest(
    session: Session, run_id, monitor: Monitor, zones: ZoneCatalog, content: bytes, now: datetime
) -> PollResult:
    feed_path = str(monitor.config.resolved_feed())
    feed_sha256 = _sha256(content)
    accepted_content = {
        (source, item): digest
        for source, item, digest in session.execute(
            select(Report.source_id, Report.item_id, Report.content_sha256).where(
                Report.run_id == run_id
            )
        )
    }
    recorded_lines = set(
        session.scalars(select(ReportRejection.line_sha256).where(ReportRejection.run_id == run_id))
    )
    catalog_zones = set(zones.zones)
    accepted = rejected = not_yet = 0

    def reject(verdict: Rejected, line_sha256: str, line_number: int) -> None:
        nonlocal rejected
        rejected += 1
        recorded_lines.add(line_sha256)
        rejection = ReportRejection(
            rejection_id=uuid4(),
            run_id=run_id,
            line_sha256=line_sha256,
            reason=verdict.code.value,
            detail=verdict.detail[:500],
            source_id=verdict.source_id,
            item_id=verdict.item_id,
            feed_path=feed_path,
            feed_sha256=feed_sha256,
            line_number=line_number,
            rejected_at=now,
        )
        session.add(rejection)
        record_event(
            session,
            "ReportRejected",
            run_id=run_id,
            payload={
                "rejection_id": str(rejection.rejection_id),
                "reason": rejection.reason,
                "detail": rejection.detail,
                "source_id": rejection.source_id,
                "item_id": rejection.item_id,
                "feed_sha256": feed_sha256,
                "line_number": line_number,
            },
        )

    lines = content.split(b"\n")
    for line_number, raw in enumerate(lines, start=1):
        # The last piece has no newline when the feed ends mid-line (e.g. read mid-write).
        unterminated = line_number == len(lines) and not content.endswith(b"\n")
        raw = raw.strip()
        if not raw:
            continue
        line_sha256 = _sha256(raw)
        if line_sha256 in recorded_lines:
            continue  # already rejected in this run
        try:
            parsed = parse(raw.decode("utf-8"))
        except UnicodeDecodeError:
            parsed = Rejected(RejectionCode.MALFORMED, "not UTF-8")
        if isinstance(parsed, Rejected):
            if unterminated:
                # Possibly still being written: check it again on the next poll instead of
                # recording a rejection for a partial line. A complete final line still counts.
                not_yet += 1
                continue
            reject(parsed, line_sha256, line_number)
            continue
        key = (parsed.source_id, parsed.item_id)
        if key in accepted_content:
            if accepted_content[key] != parsed.content_sha256():
                reject(
                    Rejected(
                        RejectionCode.CHANGED_DUPLICATE,
                        "already accepted with different content; the first version is kept",
                        *key,
                    ),
                    line_sha256,
                    line_number,
                )
            continue  # an exact repeat is the same report
        verdict = check(parsed, now, monitor.config, catalog_zones)
        if isinstance(verdict, Rejected):
            reject(verdict, line_sha256, line_number)
            continue
        if isinstance(verdict, NotYet):
            not_yet += 1
            continue
        item = verdict.item
        report = Report(
            report_id=uuid4(),
            run_id=run_id,
            source_id=item.source_id,
            item_id=item.item_id,
            published_at=item.published_at,
            ingested_at=now,
            zone_id=item.zone_id,
            text=item.text,
            content_sha256=item.content_sha256(),
            feed_path=feed_path,
            feed_sha256=feed_sha256,
            line_number=line_number,
        )
        session.add(report)
        accepted_content[key] = report.content_sha256
        accepted += 1
        record_event(
            session,
            "ReportIngested",
            run_id=run_id,
            payload={
                "report_id": str(report.report_id),
                "source_id": item.source_id,
                "item_id": item.item_id,
                "zone_id": item.zone_id,
                "published_at": item.published_at.isoformat(),
                "feed_sha256": feed_sha256,
                "line_number": line_number,
            },
        )
    session.flush()
    return PollResult("polled", accepted, rejected, not_yet)


async def run_poller(app: FastAPI, monitor: Monitor) -> None:
    """Poll forever at the configured interval; one failed poll never stops the loop."""

    interval = monitor.config.poll_interval_s
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(
                poll_once, app.state.database, monitor, app.state.zones, app.state.clock()
            )
        except Exception:  # noqa: BLE001 - logged; the next poll retries
            logger.exception("report poll failed")
