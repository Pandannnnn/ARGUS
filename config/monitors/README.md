# Report monitors

A monitor says which controlled report feed the backend polls and which items it accepts (M1-REP01). Select one with `ARGUS_REPORT_MONITOR=config/monitors/demo.json`. When the variable is unset, report polling is off. The backend validates the file at startup, and an invalid file or an unknown watched zone stops startup. Each run records the file's SHA-256 in its manifest.

| Field | Meaning |
|---|---|
| `feed_path` | JSON-lines feed file. A relative path is anchored at the repository root. |
| `poll_interval_s` | Seconds between polls (default 5). |
| `sources` | Allowed source IDs. Anything else is `source_not_allowed`. |
| `zone_ids` | Watched catalog zones. Another catalog zone is `zone_not_monitored`; a place that is not a catalog zone ID is `unknown_zone`. |
| `max_age_s` | Rolling look-back (default 21600 s = 6 h). Older items are `outside_window`. |
| `future_tolerance_s` | Items further ahead than this (default 60 s) are not yet eligible. They are re-checked on later polls, not rejected. |

Each feed line is one JSON object with exactly these fields: `source_id`, `item_id`, `published_at` (ISO-8601 with a timezone), `zone_id` and `text`. A final line without a newline that does not parse yet is treated as still being written: it is checked again on the next poll, not rejected.

`demo.json` reads `data/feeds/demo.jsonl` under the git-ignored `data/` folder. Append to it with:

```bash
argus-admin reports emit demo-zone-a "Water rising near the school"
```

The SITL console stack (`sitl_executor.sh console`) writes a copy of `demo.json` to its run directory (`<run>/monitor.json`) that points at a feed of its own (`<run>/feed.jsonl`). Each session therefore starts with an empty feed. Export `ARGUS_REPORT_MONITOR` from the run's `console.json` and `reports emit` appends to that session's feed.

The run's reports and rejections are listed at `GET /api/v1/reports` and `GET /api/v1/reports/rejections`.

Changing a monitor is a reviewed code change. M2 Run setup (ADR 0023) will let the operator choose these values per run.
