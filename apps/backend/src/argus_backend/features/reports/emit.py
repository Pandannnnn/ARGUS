"""Append a report to the controlled feed file (demo and test helper).

It writes into the feed instead of the database, so the report still arrives only through
the poller and the feed file stays a complete, replayable input. It does not validate: the
poller decides, so a deliberately wrong item shows up as a rejection.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


def append_item(
    feed: Path,
    *,
    source_id: str,
    zone_id: str,
    text: str,
    item_id: str | None = None,
    published_at: datetime | None = None,
) -> dict[str, str]:
    item = {
        "source_id": source_id,
        "item_id": item_id or f"emit-{uuid4().hex[:12]}",
        "published_at": (published_at or datetime.now(UTC)).isoformat(),
        "zone_id": zone_id,
        "text": text,
    }
    feed.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(item, ensure_ascii=False) + "\n"
    if _ends_mid_line(feed):
        line = "\n" + line  # never glue the new item onto an unterminated last line
    with feed.open("a", encoding="utf-8") as handle:
        handle.write(line)
    return item


def _ends_mid_line(feed: Path) -> bool:
    if not feed.exists() or feed.stat().st_size == 0:
        return False
    with feed.open("rb") as handle:
        handle.seek(-1, 2)
        return handle.read(1) != b"\n"
