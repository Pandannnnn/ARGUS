"""Report views served to the operator and to the agent's context tools."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReportView(_Model):
    report_id: UUID
    run_id: UUID
    source_id: str
    item_id: str
    published_at: datetime
    ingested_at: datetime
    zone_id: str
    text: str
    content_sha256: str
    feed_path: str
    feed_sha256: str
    """The feed file as read when the report was accepted."""
    line_number: int


class ReportRejectionView(_Model):
    rejection_id: UUID
    run_id: UUID
    reason: str
    detail: str
    source_id: str | None
    item_id: str | None
    feed_path: str
    feed_sha256: str
    line_number: int
    line_sha256: str
    rejected_at: datetime
