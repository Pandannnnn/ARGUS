"""Pure normalization of one feed line: no clock, database or file access.

Checks run in a fixed order so every line gets the same verdict on every poll:
malformed (``parse``) → duplicate (in the poller, which needs stored reports) → source →
zone → window (``check``). A place that is not a catalog zone ID is rejected, never guessed.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from argus_backend.features.reports.monitor import MonitorConfig

MAX_TEXT = 2000
MAX_ITEM_ID = 200
FIELDS = frozenset({"source_id", "item_id", "published_at", "zone_id", "text"})


class RejectionCode(StrEnum):
    MALFORMED = "malformed"
    SOURCE_NOT_ALLOWED = "source_not_allowed"
    UNKNOWN_ZONE = "unknown_zone"
    ZONE_NOT_MONITORED = "zone_not_monitored"
    OUTSIDE_WINDOW = "outside_window"
    CHANGED_DUPLICATE = "changed_duplicate"


@dataclass(frozen=True)
class Item:
    """A normalized feed item: UTC time, catalog zone ID, trimmed text."""

    source_id: str
    item_id: str
    published_at: datetime
    zone_id: str
    text: str

    def content_sha256(self) -> str:
        canonical = json.dumps(
            {
                "source_id": self.source_id,
                "item_id": self.item_id,
                "published_at": self.published_at.isoformat(),
                "zone_id": self.zone_id,
                "text": self.text,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Rejected:
    code: RejectionCode
    detail: str
    source_id: str | None = None
    item_id: str | None = None


@dataclass(frozen=True)
class NotYet:
    """Published too far in the future; re-checked on later polls, never recorded."""

    item: Item


@dataclass(frozen=True)
class Eligible:
    item: Item


Verdict = Eligible | Rejected | NotYet


def _text(raw: dict[str, Any], key: str, limit: int) -> str | None:
    value = raw.get(key)
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if 0 < len(value) <= limit else None


def parse(line: str) -> Item | Rejected:
    """Structure and normalization only (no policy)."""

    try:
        raw = json.loads(line)
    except json.JSONDecodeError as error:
        return Rejected(RejectionCode.MALFORMED, f"not JSON: {error.msg}")
    if not isinstance(raw, dict):
        return Rejected(RejectionCode.MALFORMED, "a feed line must be a JSON object")
    source_id, item_id = _text(raw, "source_id", 64), _text(raw, "item_id", MAX_ITEM_ID)
    ids = {"source_id": source_id, "item_id": item_id}
    unexpected = sorted(set(raw) - FIELDS)
    if unexpected:
        return Rejected(
            RejectionCode.MALFORMED, f"unexpected fields: {', '.join(unexpected)}", **ids
        )
    missing = [key for key in ("source_id", "item_id") if ids[key] is None]
    if missing:
        return Rejected(RejectionCode.MALFORMED, f"missing or invalid {', '.join(missing)}", **ids)
    published = raw.get("published_at")
    try:
        when = datetime.fromisoformat(published) if isinstance(published, str) else None
    except ValueError:
        when = None
    if when is None:
        return Rejected(RejectionCode.MALFORMED, "published_at must be an ISO-8601 time", **ids)
    if when.tzinfo is None or when.utcoffset() is None:
        # Guessing the zone could move a report hours into or out of the window.
        return Rejected(RejectionCode.MALFORMED, "published_at has no timezone", **ids)
    zone = raw.get("zone_id")
    if not isinstance(zone, str) or not zone.strip():
        return Rejected(RejectionCode.MALFORMED, "missing zone_id", **ids)
    text = _text(raw, "text", MAX_TEXT)
    if text is None:
        return Rejected(RejectionCode.MALFORMED, f"text must be 1–{MAX_TEXT} characters", **ids)
    return Item(source_id, item_id, when.astimezone(UTC), zone.strip().lower(), text)  # type: ignore[arg-type]


def check(parsed: Item, now: datetime, config: MonitorConfig, catalog_zones: set[str]) -> Verdict:
    """Monitor policy for a parsed item: source → zone → window."""

    ids = {"source_id": parsed.source_id, "item_id": parsed.item_id}
    if parsed.source_id not in config.sources:
        return Rejected(
            RejectionCode.SOURCE_NOT_ALLOWED, f"source {parsed.source_id!r} is not allowed", **ids
        )
    if parsed.zone_id not in catalog_zones:
        return Rejected(
            RejectionCode.UNKNOWN_ZONE, f"{parsed.zone_id!r} is not a catalog zone", **ids
        )
    if parsed.zone_id not in config.zone_ids:
        return Rejected(RejectionCode.ZONE_NOT_MONITORED, f"{parsed.zone_id} is not watched", **ids)
    age = now - parsed.published_at
    if age > timedelta(seconds=config.max_age_s):
        return Rejected(
            RejectionCode.OUTSIDE_WINDOW,
            f"published {age.total_seconds():.0f} s ago; the window is {config.max_age_s:g} s",
            **ids,
        )
    if -age > timedelta(seconds=config.future_tolerance_s):
        return NotYet(parsed)
    return Eligible(parsed)
