"""Controlled report feed: polling, normalization, deduplication and provenance (M1-REP01).

``poll_once`` is driven with a test clock and a temporary feed; one test lets the background
loop ingest on its own schedule.
"""

import hashlib
import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from argus_backend import cli
from argus_backend.app import create_app
from argus_backend.features.reports.poller import poll_once
from argus_backend.infrastructure.auth import PrincipalStore
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient

NOW = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)
MONITOR = {
    "poll_interval_s": 3600,  # tests poll explicitly unless they shorten it
    "sources": ["synthetic-ndrrmc", "synthetic-barangay"],
    "zone_ids": ["demo-zone-a"],
    "max_age_s": 6 * 3600,
    "future_tolerance_s": 60,
}
LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}


@pytest.fixture
def tokens(principals_file):
    store = PrincipalStore(principals_file)
    return {
        "operator": store.add(PrincipalKind.OPERATOR)[1],
        "agent": store.add(PrincipalKind.AGENT)[1],
        "uav-1": store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")[1],
    }


@pytest.fixture
def feed(tmp_path):
    return tmp_path / "feed.jsonl"


@pytest.fixture
def zones(tmp_path):
    """The real catalog plus a second, unwatched zone."""

    directory = tmp_path / "zones"
    directory.mkdir()
    real = json.loads((Path(__file__).parents[3] / "config/zones/demo-zone-a.json").read_text())
    (directory / "demo-zone-a.json").write_text(json.dumps(real))
    other = json.loads(json.dumps(real))
    other["zone"]["zone_id"] = "demo-zone-b"
    (directory / "demo-zone-b.json").write_text(json.dumps(other))
    return directory


def write_monitor(tmp_path, feed, **overrides):
    path = tmp_path / "monitor.json"
    path.write_text(json.dumps({"feed_path": str(feed), **MONITOR, **overrides}))
    return path


@pytest.fixture
def app_settings(settings, tmp_path, feed, zones):
    return replace(settings, zones_dir=zones, report_monitor=write_monitor(tmp_path, feed))


def item(
    n=1,
    *,
    source="synthetic-ndrrmc",
    zone="demo-zone-a",
    at: datetime | str = NOW,
    text=None,
    **extra,
):
    return {
        "source_id": source,
        "item_id": f"item-{n}",
        "published_at": at.isoformat() if isinstance(at, datetime) else at,
        "zone_id": zone,
        "text": text or f"Report {n}: people on rooftops.",
        **extra,
    }


def write(feed, *lines):
    feed.write_text("".join((json.dumps(x) if isinstance(x, dict) else x) + "\n" for x in lines))


def append(feed, *lines):
    with feed.open("a") as handle:
        handle.write("".join((json.dumps(x) if isinstance(x, dict) else x) + "\n" for x in lines))


def auth(tokens, who):
    return {"Authorization": f"Bearer {tokens[who]}"}


class Backend:
    def __init__(self, settings, tokens):
        self.client = TestClient(create_app(settings))
        self.client.__enter__()
        self.tokens = tokens
        self.now = NOW

    @property
    def app(self):
        return self.client.app

    def poll(self, now=None):
        state = self.app.state
        return poll_once(state.database, state.report_monitor, state.zones, now or self.now)

    def start_run(self):
        response = self.client.post("/api/v1/runs", json={}, headers=auth(self.tokens, "operator"))
        assert response.status_code == 201, response.text
        return response.json()["run_id"]

    def end_run(self, run_id):
        response = self.client.post(
            f"/api/v1/runs/{run_id}/end", headers=auth(self.tokens, "operator")
        )
        assert response.status_code == 200, response.text

    def get(self, path, who="agent"):
        response = self.client.get(path, headers=auth(self.tokens, who))
        assert response.status_code == 200, response.text
        return response.json()

    def reports(self, **query):
        suffix = f"?run_id={query['run_id']}" if query else ""
        return self.get(f"/api/v1/reports{suffix}")

    def rejections(self):
        return self.get("/api/v1/reports/rejections")

    def events(self, run_id):
        exported = self.get(f"/api/v1/runs/{run_id}/export", who="operator")
        return [e for e in exported["events"] if e["event_type"].startswith("Report")]

    def close(self):
        self.client.__exit__(None, None, None)


@pytest.fixture
def backend(app_settings, tokens):
    backend = Backend(app_settings, tokens)
    yield backend
    backend.close()


def test_eligible_reports_are_ingested_with_provenance(backend, feed):
    run_id = backend.start_run()
    write(feed, item(1), item(2, source="synthetic-barangay", at=NOW - timedelta(hours=1)))
    result = backend.poll()
    assert (result.status, result.accepted, result.rejected) == ("polled", 2, 0)

    reports = backend.reports()
    assert [r["item_id"] for r in reports] == ["item-1", "item-2"]  # newest published first
    first = reports[0]
    feed_sha256 = "sha256:" + hashlib.sha256(feed.read_bytes()).hexdigest()
    assert first["run_id"] == run_id and first["zone_id"] == "demo-zone-a"
    assert first["feed_path"] == str(feed) and first["feed_sha256"] == feed_sha256
    assert first["line_number"] == 1 and first["published_at"] == "2026-11-05T10:00:00Z"
    events = backend.events(run_id)
    assert [e["event_type"] for e in events] == ["ReportIngested", "ReportIngested"]
    assert events[0]["payload"]["report_id"] == first["report_id"]
    assert events[0]["payload"]["feed_sha256"] == feed_sha256


def test_normalizes_time_and_zone_identifiers(backend, feed):
    backend.start_run()
    write(feed, item(1, zone="  Demo-Zone-A ", at="2026-11-05T18:00:00+08:00", text="  hi  "))
    backend.poll()
    (report,) = backend.reports()
    assert report["zone_id"] == "demo-zone-a"
    assert report["published_at"] == "2026-11-05T10:00:00Z"
    assert report["text"] == "hi"


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        (item(source="twitter"), "source_not_allowed"),
        (item(zone="old school on rizal st"), "unknown_zone"),
        (item(zone="demo-zone-b"), "zone_not_monitored"),
        (item(at=NOW - timedelta(hours=6, seconds=1)), "outside_window"),
        ("{not json", "malformed"),
        ("[1, 2]", "malformed"),
        (item(at="2026-11-05T10:00:00"), "malformed"),  # no timezone: never guessed
        (item(at="yesterday"), "malformed"),
        (item(text="   "), "malformed"),
        (item(lat=14.6), "malformed"),
        ({k: v for k, v in item().items() if k != "item_id"}, "malformed"),
    ],
)
def test_ineligible_items_are_rejected_once_with_a_reason(backend, feed, line, reason):
    run_id = backend.start_run()
    write(feed, line)
    for _ in range(3):  # repeated polls stay quiet
        backend.poll()
    assert backend.reports() == []
    (rejection,) = backend.rejections()
    assert rejection["reason"] == reason and rejection["line_number"] == 1
    assert [e["event_type"] for e in backend.events(run_id)] == ["ReportRejected"]


def test_invalid_utf8_is_malformed(backend, feed):
    backend.start_run()
    feed.write_bytes(b'{"source_id": "\xff"}\n')
    backend.poll()
    assert [r["reason"] for r in backend.rejections()] == ["malformed"]


def test_window_boundaries_and_future_items(backend, feed):
    backend.start_run()
    write(
        feed,
        item(1, at=NOW - timedelta(hours=6)),  # exactly max_age: still inside
        item(2, at=NOW + timedelta(seconds=60)),  # exactly the tolerance: accepted
        item(3, at=NOW + timedelta(seconds=61)),  # not yet: re-checked, not rejected
    )
    result = backend.poll()
    assert (result.accepted, result.rejected, result.not_yet) == (2, 0, 1)
    assert backend.rejections() == []
    result = backend.poll(NOW + timedelta(seconds=1))
    assert (result.accepted, result.not_yet) == (1, 0)
    assert sorted(r["item_id"] for r in backend.reports()) == ["item-1", "item-2", "item-3"]


def test_duplicates_changed_repeats_and_corroboration(backend, feed):
    backend.start_run()
    write(
        feed,
        item(1),
        item(1),  # exact repeat in the same read
        item(1, zone="DEMO-ZONE-A", at="2026-11-05T18:00:00+08:00"),  # same after normalizing
        item(1, source="synthetic-barangay"),  # another source: corroboration, kept
    )
    backend.poll()
    assert len(backend.reports()) == 2 and backend.rejections() == []

    append(feed, item(1, text="Edited: water is now chest-deep."))
    for _ in range(2):
        backend.poll()
    (report,) = [r for r in backend.reports() if r["source_id"] == "synthetic-ndrrmc"]
    assert report["text"] == "Report 1: people on rooftops."  # the first version is kept
    (rejection,) = backend.rejections()
    assert rejection["reason"] == "changed_duplicate" and rejection["item_id"] == "item-1"


def test_an_edited_rejected_line_is_assessed_again(backend, feed):
    backend.start_run()
    write(feed, item(1, zone="demo-zone-x"))
    backend.poll()
    write(feed, item(1))  # fixed in place
    backend.poll()
    assert [r["item_id"] for r in backend.reports()] == ["item-1"]
    assert [r["reason"] for r in backend.rejections()] == ["unknown_zone"]


def test_a_partly_written_last_line_waits_for_the_rest(backend, feed):
    run_id = backend.start_run()
    full = json.dumps(item(1)) + "\n"
    feed.write_text(full[:30])  # read mid-write: no newline yet
    assert backend.poll().not_yet == 1
    feed.write_text(full)
    assert backend.poll().accepted == 1
    feed.write_text(full + json.dumps(item(2)))  # complete but unterminated (hand edit)
    assert backend.poll().accepted == 1
    assert sorted(r["item_id"] for r in backend.reports()) == ["item-1", "item-2"]
    assert backend.rejections() == []
    assert not [e for e in backend.events(run_id) if e["event_type"] == "ReportRejected"]


def test_restart_does_not_duplicate_committed_reports(app_settings, tokens, feed):
    first = Backend(app_settings, tokens)
    run_id = first.start_run()
    write(feed, item(1), item(2, zone="nowhere"))
    first.poll()
    first.close()

    second = Backend(app_settings, tokens)
    try:
        append(feed, item(3))
        result = second.poll()
        assert (result.accepted, result.rejected) == (1, 0)
        assert sorted(r["item_id"] for r in second.reports()) == ["item-1", "item-3"]
        assert len(second.rejections()) == 1
        assert [e["event_type"] for e in second.events(run_id)] == [
            "ReportIngested",
            "ReportRejected",
            "ReportIngested",
        ]
    finally:
        second.close()


def test_idle_without_a_run_and_each_run_gets_its_own_copy(backend, feed):
    write(feed, item(1))
    assert backend.poll().status == "idle"
    assert backend.reports() == []

    first = backend.start_run()
    backend.poll()
    (one,) = backend.reports()
    backend.end_run(first)
    assert backend.poll().status == "idle"
    assert backend.reports() == []  # no active run selected

    second = backend.start_run()
    backend.poll()
    (two,) = backend.reports()
    assert two["item_id"] == one["item_id"] and two["report_id"] != one["report_id"]
    assert [r["report_id"] for r in backend.reports(run_id=first)] == [one["report_id"]]
    assert two["run_id"] == second


def test_feed_failure_is_recorded_once_and_creates_nothing(backend, feed):
    run_id = backend.start_run()
    for _ in range(3):
        assert backend.poll().status == "feed_failed"  # the file does not exist yet
    write(feed, item(1))
    backend.poll()
    backend.poll()
    feed.unlink()
    backend.poll()
    assert [e["event_type"] for e in backend.events(run_id)] == [
        "ReportFeedFailed",
        "ReportFeedRecovered",
        "ReportIngested",
        "ReportFeedFailed",
    ]
    failed = backend.events(run_id)[0]["payload"]
    assert "feed file not found" in failed["error"]
    missions = backend.get("/api/v1/missions", who="operator")
    assert missions == []  # a report never becomes a mission by itself


def test_missions_may_cite_only_accepted_reports_of_the_active_run(backend, feed):
    first = backend.start_run()
    write(feed, item(1))
    backend.poll()
    (old,) = backend.reports()
    backend.end_run(first)
    backend.start_run()
    backend.poll()
    (current,) = backend.reports()

    def propose(report_ids):
        body = {
            "schema_version": 1,
            "proposal_id": str(uuid4()),
            "objective": "Search demo zone A",
            "zone_id": "demo-zone-a",
            "eligible_uav_ids": ["uav-1"],
            "requested_task_classes": ["zone_survey"],
            "requested_limits": LIMITS,
            "source_report_ids": report_ids,
            "rationale": "Rooftop report.",
            "proposed_at": "2026-11-05T10:00:00Z",
        }
        return backend.client.post(
            "/api/v1/missions/proposals", json=body, headers=auth(backend.tokens, "agent")
        )

    invented = str(uuid4())
    for cited in ([invented], [old["report_id"]], [current["report_id"], invented]):
        response = propose(cited)
        assert response.status_code == 409 and response.json()["reason"] == "unknown_report"
    assert backend.get("/api/v1/missions", who="operator") == []
    response = propose([current["report_id"]])
    assert response.status_code == 201, response.text
    assert response.json()["source_report_ids"] == [current["report_id"]]


def test_reports_are_read_with_context_scope_only(backend):
    backend.start_run()
    for path in ("/api/v1/reports", "/api/v1/reports/rejections"):
        assert backend.client.get(path, headers=auth(backend.tokens, "uav-1")).status_code == 403
        assert backend.client.get(path).status_code == 401
        assert backend.client.post(path, json={}).status_code == 405  # no manual submission


def test_the_backend_polls_on_its_own_schedule(settings, tokens, tmp_path, feed, zones):
    monitor = write_monitor(tmp_path, feed, poll_interval_s=0.05)
    backend = Backend(replace(settings, zones_dir=zones, report_monitor=monitor), tokens)
    try:
        backend.app.state.clock = lambda: datetime.now(UTC)
        run_id = backend.start_run()
        write(feed, item(1, at=datetime.now(UTC)))
        deadline = time.monotonic() + 5
        while not backend.reports() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert [r["item_id"] for r in backend.reports()] == ["item-1"]
        manifest = backend.get(f"/api/v1/runs/{run_id}/export", who="operator")["manifest"]
        assert manifest["report_monitor"]["sha256"].startswith("sha256:")
        assert manifest["report_monitor"]["feed_path"] == str(feed)
    finally:
        backend.close()


def test_polling_is_off_without_a_monitor(settings, tokens):
    backend = Backend(settings, tokens)
    try:
        backend.start_run()
        assert backend.app.state.report_monitor is None
        assert backend.reports() == [] and backend.rejections() == []
    finally:
        backend.close()


def test_an_invalid_monitor_stops_startup(settings, tmp_path, feed, zones):
    for overrides in ({"zone_ids": ["no-such-zone"]}, {"sources": []}, {"surprise": 1}):
        monitor = write_monitor(tmp_path, feed, **overrides)
        app = create_app(replace(settings, zones_dir=zones, report_monitor=monitor))
        with pytest.raises(ValueError):
            with TestClient(app):
                pass


def test_emit_appends_an_item_the_poller_accepts(backend, feed, app_settings, monkeypatch):
    monkeypatch.setattr(cli.Settings, "from_environment", classmethod(lambda cls: app_settings))
    backend.start_run()
    assert cli.main(["reports", "emit", "demo-zone-a", "Water rising near the school"]) == 0
    assert cli.main(["reports", "emit", "nowhere", "Lost", "--source", "synthetic-barangay"]) == 0
    lines = [json.loads(line) for line in feed.read_text().splitlines()]
    assert [line["source_id"] for line in lines] == ["synthetic-barangay", "synthetic-barangay"]
    backend.poll(datetime.fromisoformat(lines[0]["published_at"]))
    assert [r["text"] for r in backend.reports()] == ["Water rising near the school"]
    assert [r["reason"] for r in backend.rejections()] == ["unknown_zone"]


def test_emit_never_joins_an_unterminated_last_line(backend, feed, app_settings, monkeypatch):
    monkeypatch.setattr(cli.Settings, "from_environment", classmethod(lambda cls: app_settings))
    backend.start_run()
    feed.write_text(json.dumps(item(1, at=datetime.now(UTC))))  # hand edit, no final newline
    assert cli.main(["reports", "emit", "demo-zone-a", "Second report"]) == 0
    lines = [json.loads(line) for line in feed.read_text().splitlines()]
    assert [line["text"] for line in lines] == ["Report 1: people on rooftops.", "Second report"]
    backend.poll(datetime.fromisoformat(lines[1]["published_at"]))
    assert len(backend.reports()) == 2 and backend.rejections() == []
