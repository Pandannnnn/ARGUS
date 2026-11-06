"""Accepted reports, recorded rejections and feed health, all scoped to one run.

Unique keys make repeated polls and restarts idempotent: an item is accepted once per run
(source, item ID) and a rejected line is recorded once per run (its content hash).
"""

from datetime import datetime
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("run_id", "source_id", "item_id"),)

    report_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    source_id: Mapped[str] = mapped_column(String(64))
    item_id: Mapped[str] = mapped_column(String(200))
    published_at: Mapped[datetime] = mapped_column(UtcDateTime)
    ingested_at: Mapped[datetime] = mapped_column(UtcDateTime)
    zone_id: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(71))
    """Hash of the normalized item; a changed repeat is detected against it."""
    feed_path: Mapped[str] = mapped_column(String(500))
    feed_sha256: Mapped[str] = mapped_column(String(71))
    """The feed file as read when this report was accepted (provenance)."""
    line_number: Mapped[int] = mapped_column(Integer)


class ReportRejection(Base):
    __tablename__ = "report_rejections"
    __table_args__ = (UniqueConstraint("run_id", "line_sha256"),)

    rejection_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"))
    line_sha256: Mapped[str] = mapped_column(String(71))
    """Hash of the raw line: the same line is recorded once; an edited line is new."""
    reason: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(String(500))
    source_id: Mapped[str | None] = mapped_column(String(64))
    item_id: Mapped[str | None] = mapped_column(String(200))
    feed_path: Mapped[str] = mapped_column(String(500))
    feed_sha256: Mapped[str] = mapped_column(String(71))
    line_number: Mapped[int] = mapped_column(Integer)
    rejected_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ReportFeedHealth(Base):
    """The current feed failure of a run, if any, so an outage is recorded once."""

    __tablename__ = "report_feed_health"

    run_id: Mapped[UUID] = mapped_column(ForeignKey("runs.run_id"), primary_key=True)
    error: Mapped[str | None] = mapped_column(String(500))
    since: Mapped[datetime | None] = mapped_column(UtcDateTime)
