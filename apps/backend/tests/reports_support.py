"""Seed an accepted report so mission tests can cite a real one (M1-REP01 provenance check)."""

from datetime import UTC, datetime
from uuid import UUID

from argus_backend.features.reports.models import Report
from argus_backend.features.runs.recording import require_active_run

REPORT_ID = UUID("5f0c1a52-0000-4000-8000-000000000001")


def seed_report(app, report_id: UUID = REPORT_ID, zone_id: str = "demo-zone-a") -> UUID:
    """Insert one accepted report into the active run, as the poller would."""

    now = datetime(2026, 11, 4, 7, 55, tzinfo=UTC)
    with app.state.database.unit_of_work() as session:
        session.add(
            Report(
                report_id=report_id,
                run_id=require_active_run(session).run_id,
                source_id="synthetic-ndrrmc",
                item_id=f"seed-{report_id.hex[:8]}",
                published_at=now,
                ingested_at=now,
                zone_id=zone_id,
                text="People reported on rooftops in zone A.",
                content_sha256="sha256:" + "0" * 64,
                feed_path="tests/feed.jsonl",
                feed_sha256="sha256:" + "0" * 64,
                line_number=1,
            )
        )
    return report_id
