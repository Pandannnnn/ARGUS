"""The HTTP thread against a controlled backend: claim, ordered delivery, link state, and the
10 Hz heartbeat staying on time while the backend hangs."""

import json
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from argus_executor.flight import Flight, Limits
from argus_executor.sync import Backend, SyncConfig, SyncWorker
from conftest import RUN_ID, FakePx4, command, states


class FakeBackend:
    def __init__(self) -> None:
        self.command: dict | None = None
        self.state = "queued"
        self.abort: dict | None = None
        self.events: list[dict] = []
        self.telemetry: list[dict] = []
        self.runtime: list[dict] = []
        self.hang_s = 0.0
        self.refuse_events = False
        self.auth_status: int | None = None
        backend = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_POST(self) -> None:  # noqa: N802
                if backend.hang_s:
                    time.sleep(backend.hang_s)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                assert self.headers["Authorization"] == "Bearer executor-token"
                status, reply = backend.route(self.path, body)
                data = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def route(self, path: str, body: dict):
        if self.auth_status is not None:
            return self.auth_status, {"reason": "unauthenticated"}
        if path.endswith("/commands/claim"):
            if self.command is None:
                return 200, {"command": None, "state": None, "run_id": None, "claim_count": 0}
            return 200, {
                "command": self.command,
                "state": self.state,
                "run_id": RUN_ID,
                "claim_count": 1,
                "abort": self.abort,
            }
        if path.endswith("/events"):
            if self.refuse_events:
                return 409, {"reason": "invalid_transition"}
            self.events.append(body)
            self.state = body["state"]
            return 200, {"state": body["state"]}
        if path.endswith("/telemetry"):
            self.telemetry.append(body)
            return 200, {"accepted": True}
        if path == "/api/v1/executors/uav-1/runtime":
            self.runtime.append(body)
            return 200, {"accepted": True, "detail": "stored"}
        return 404, {}

    def close(self) -> None:
        self.server.shutdown()


@pytest.fixture
def backend():
    fake = FakeBackend()
    yield fake
    fake.close()


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def worker(backend, journal, clock=None, telemetry=None, timeout_s=3.0):
    return SyncWorker(
        Backend(backend.url, "executor-token", timeout_s=timeout_s),
        journal,
        SyncConfig(uav_id="uav-1"),
        telemetry=telemetry or (lambda: {"sequence": 1}),
        sim_ns=lambda: 5,
        clock=clock or time.monotonic,
    )


def test_claim_journals_once_and_delivers_events_in_order(backend, journal):
    backend.command = command()
    sync = worker(backend, journal)
    sync.step()
    assert [e["state"] for e in backend.events] == ["received"]
    event = backend.events[0]
    assert event["metadata"]["run_id"] == RUN_ID and event["metadata"]["producer_id"] == "uav-1"
    assert event["execution_id"] == backend.command["execution_id"]
    journal.report(backend.command["execution_id"], "started", 10)
    journal.report(backend.command["execution_id"], "completed", 20)
    sync._next_claim = 0
    sync.step()  # a duplicate delivery of the same command: no second "received"
    assert [e["state"] for e in backend.events] == ["received", "started", "completed"]
    assert sync.new_commands == 1 and backend.telemetry


def test_events_wait_while_the_backend_is_down_and_link_is_lost(journal):
    clock = Clock()
    down = Backend("http://127.0.0.1:9", "executor-token", timeout_s=0.2)  # nothing listens
    cmd = command()
    journal.accept(cmd, RUN_ID, 1)
    sync = SyncWorker(down, journal, SyncConfig(uav_id="uav-1"), lambda: None, lambda: 1, clock)
    sync.step()
    assert not sync.link_ok() and states(journal) == ["received"]  # still queued
    sync._contact()
    assert sync.link_ok()
    clock.now += 10.5
    assert not sync.link_ok()


def test_restates_after_a_lost_acknowledgement_and_relays_abort(backend, journal):
    backend.command = command()
    sync = worker(backend, journal)
    sync.step()
    backend.state = "uncertain"  # the backend never saw it (e.g. lost response)
    backend.abort = {"action": "land_here", "requested_at": datetime.now(UTC).isoformat()}
    sync._next_claim = 0
    sync.step()
    assert [e["state"] for e in backend.events] == ["received", "received"]
    assert backend.events[0]["metadata"]["event_id"] != backend.events[1]["metadata"]["event_id"]
    assert journal.get(backend.command["execution_id"]).abort_action == "land_here"


def test_a_refused_event_does_not_block_the_queue(backend, journal):
    cmd = command()
    journal.accept(cmd, RUN_ID, 1)
    journal.report(cmd["execution_id"], "started", 2)
    backend.refuse_events = True
    worker(backend, journal).step()
    assert journal.pending() == []


@pytest.mark.parametrize("status", [401, 403])
def test_an_auth_refusal_keeps_events_queued_and_is_not_contact(backend, journal, status):
    clock = Clock()
    cmd = command()
    journal.accept(cmd, RUN_ID, 1)
    journal.report(cmd["execution_id"], "completed", 2)
    backend.auth_status = status  # e.g. a wrong or rotated executor key
    sync = worker(backend, journal, clock=clock)
    sync.step()
    assert states(journal) == ["received", "completed"]  # nothing dropped
    assert not sync.link_ok()  # refusals never keep the interruption policy away
    backend.auth_status = None
    sync._next_claim = sync._next_telemetry = 0
    sync.step()
    assert [e["state"] for e in backend.events] == ["received", "completed"]
    assert journal.pending() == [] and sync.link_ok()


def test_the_heartbeat_keeps_10_hz_while_http_hangs(backend, journal):
    # This test runs on the real clock, so the command must expire relative to now.
    backend.command = command(expires=datetime.now(UTC) + timedelta(minutes=10))
    backend.hang_s = 2.5  # every request stalls
    px4 = FakePx4()
    flight = Flight(journal, "uav-1", Limits())
    sync = worker(backend, journal, telemetry=lambda: {"sequence": 1}, timeout_s=2.0)
    journal.accept(backend.command, RUN_ID, 1)  # already journaled; the flight can start
    sync.start()
    beats: list[float] = []
    try:
        deadline = time.monotonic() + 3.0
        next_tick = time.monotonic()
        while time.monotonic() < deadline:
            output = flight.tick(px4.vehicle(), datetime.now(UTC), sync.link_ok(), None)
            px4.apply(output)
            if output.setpoint is not None:
                beats.append(time.monotonic())
            next_tick += 0.1
            time.sleep(max(0.0, next_tick - time.monotonic()))
    finally:
        sync.stop(timeout_s=0.1)
    gaps = [b - a for a, b in zip(beats, beats[1:], strict=False)]
    assert len(beats) >= 25  # 3 s at 10 Hz, minus the idle poll before the command
    assert max(gaps) < 0.2  # no stall while a request hangs for 2.5 s
    assert px4.armed  # it took off without waiting for the backend


def test_runtime_identity_is_reported_on_its_own_period(backend, journal):
    """#97: the runtime identity goes to the backend every runtime_s, beside telemetry."""

    clock = Clock()
    reports = iter(range(1, 100))
    sync = SyncWorker(
        Backend(backend.url, "executor-token"),
        journal,
        SyncConfig(uav_id="uav-1", runtime_s=2.0),
        telemetry=lambda: None,
        sim_ns=lambda: 5,
        clock=clock,
        runtime=lambda: {"sequence": next(reports)},
    )
    sync.step()
    clock.now += 1.0
    sync.step()
    clock.now += 1.0
    sync.step()
    assert [r["sequence"] for r in backend.runtime] == [1, 2]
    assert sync.link_ok()


def test_no_runtime_source_sends_no_runtime_report(backend, journal):
    sync = worker(backend, journal)
    sync.step()
    assert backend.runtime == [] and backend.telemetry
