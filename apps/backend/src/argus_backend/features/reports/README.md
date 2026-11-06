# Reports

Status: controlled synthetic feed implemented (M1-REP01). The approved real source is M4.

The backend polls one JSON-lines feed named by the [monitor config](../../../../../../config/monitors/README.md), normalizes each item (UTC time, catalog zone ID), applies the source, zone and window rules, deduplicates per run and keeps provenance (feed hash and line). It records rejections and feed outages once. OpenClaw reads the results; it never polls or normalizes them.

| File | Responsibility |
|---|---|
| `monitor.py` | `MonitorConfig` (feed, interval, sources, zones, window) and its digest |
| `normalize.py` | Pure parsing and policy checks for one feed line |
| `poller.py` | `poll_once` (one unit of work in the active run) and the background loop |
| `queries.py` | `GET /reports`, `GET /reports/rejections`, and `missing_reports` for Missions' citation check |
| `emit.py` | `argus-admin reports emit`: appends to the feed, never to the database |
| `models.py` | `reports`, `report_rejections`, `report_feed_health` |
