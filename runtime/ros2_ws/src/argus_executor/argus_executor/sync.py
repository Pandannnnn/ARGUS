"""The HTTP side of the executor: claim commands, deliver journaled events, send telemetry
and the runtime identity (#97).

It runs on its own thread and never touches PX4. The flight thread never waits on it: they
exchange only through the journal and a few lock-protected fields here. Every request has a
short timeout; a slow or absent backend only delays delivery (ADR 0005, ADR 0014).
"""

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from argus_executor.journal import Journal

logger = logging.getLogger(__name__)


class Unreachable(Exception):
    """No usable HTTP response: refused, timed out, DNS, a server error, or an authentication
    refusal (401/403). None of these counts as ground-link contact, and an event that meets
    one stays queued instead of being dropped."""


@dataclass
class Response:
    status: int
    body: dict


class Backend:
    def __init__(self, base_url: str, token: str, timeout_s: float = 3.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout_s = timeout_s

    def post(self, path: str, body: dict | None = None) -> Response:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(body or {}).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                return Response(response.status, json.loads(response.read() or b"{}"))
        except urllib.error.HTTPError as error:
            if error.code >= 500 or error.code in (401, 403):
                raise Unreachable(f"HTTP {error.code}") from error
            try:
                body: dict = json.loads(error.read() or b"{}")
            except ValueError:
                body = {}
            return Response(error.code, body if isinstance(body, dict) else {})
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            raise Unreachable(str(error)) from error


@dataclass(frozen=True)
class SyncConfig:
    uav_id: str
    idle_claim_s: float = 2.0
    active_claim_s: float = 1.0
    telemetry_s: float = 1.0
    runtime_s: float = 2.0
    link_timeout_s: float = 10.0
    loop_s: float = 0.1


class SyncWorker:
    """Owns all HTTP traffic. ``start()`` runs it on a daemon thread."""

    def __init__(
        self,
        backend: Backend,
        journal: Journal,
        config: SyncConfig,
        telemetry: Callable[[], dict | None],
        sim_ns: Callable[[], int],
        clock: Callable[[], float] = time.monotonic,
        runtime: Callable[[], dict | None] | None = None,
    ) -> None:
        self.backend = backend
        self.journal = journal
        self.config = config
        self.telemetry = telemetry
        self.sim_ns = sim_ns
        self.clock = clock
        self.runtime = runtime
        self._lock = threading.Lock()
        self._last_contact: float | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next_claim = 0.0
        self._next_telemetry = 0.0
        self._next_runtime = 0.0
        self.new_commands = 0

    # --- shared state (read by the flight thread) ------------------------------------------

    def link_ok(self) -> bool:
        with self._lock:
            last = self._last_contact
        return last is not None and self.clock() - last <= self.config.link_timeout_s

    def _contact(self) -> None:
        with self._lock:
            self._last_contact = self.clock()

    # --- loop -------------------------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="argus-sync", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout_s)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:  # noqa: BLE001 - never let the HTTP thread die
                logger.exception("sync step failed")
            self._stop.wait(self.config.loop_s)

    def step(self) -> None:
        now = self.clock()
        if now >= self._next_claim:
            active = self.journal.active() is not None
            self._next_claim = now + (
                self.config.active_claim_s if active else self.config.idle_claim_s
            )
            self._claim()
        self._flush()
        if now >= self._next_telemetry:
            self._next_telemetry = now + self.config.telemetry_s
            self._send_telemetry()
        if self.runtime is not None and now >= self._next_runtime:
            self._next_runtime = now + self.config.runtime_s
            self._send_runtime()

    def _claim(self) -> None:
        try:
            response = self.backend.post(f"/api/v1/executors/{self.config.uav_id}/commands/claim")
        except Unreachable as error:
            logger.debug("claim failed: %s", error)
            return
        self._contact()
        if response.status != 200:
            logger.warning("claim refused: %s %s", response.status, response.body)
            return
        command = response.body.get("command")
        if not command:
            return
        execution_id = str(command["execution_id"])
        if self.journal.accept(command, str(response.body["run_id"]), self.sim_ns()):
            self.new_commands += 1
            logger.info("journaled execution %s", execution_id)
        else:
            entry = self.journal.get(execution_id)
            # Duplicate delivery: the backend still shows an earlier state (e.g. uncertain
            # after a lost acknowledgement) and nothing is waiting to tell it. Re-state ours.
            if (
                entry is not None
                and response.body.get("state") != entry.state
                and self.journal.unsent(execution_id) == 0
            ):
                self.journal.restate(execution_id, self.sim_ns())
        abort = response.body.get("abort")
        if abort and self.journal.set_abort(execution_id, abort["action"]):
            logger.warning("operator abort for %s: %s", execution_id, abort["action"])

    def _flush(self) -> None:
        for seq, event in self.journal.pending():
            try:
                response = self.backend.post(
                    f"/api/v1/executions/{event['execution_id']}/events", event
                )
            except Unreachable as error:
                logger.debug("event delivery failed: %s", error)
                return  # keep order: retry from this event later
            self._contact()
            if response.status >= 400:
                # A permanent refusal (e.g. an invalid transition) must not block the queue.
                logger.warning("event %s refused: %s %s", seq, response.status, response.body)
            self.journal.mark_sent(seq)

    def _send_telemetry(self) -> None:
        body = self.telemetry()
        if body is None:
            return
        try:
            self.backend.post(f"/api/v1/executors/{self.config.uav_id}/telemetry", body)
        except Unreachable as error:
            logger.debug("telemetry failed: %s", error)
            return
        self._contact()

    def _send_runtime(self) -> None:
        """What this UAV's runtime loaded (#97); the backend checks it before a configured run."""

        body = self.runtime()
        if body is None:
            return
        try:
            response = self.backend.post(f"/api/v1/executors/{self.config.uav_id}/runtime", body)
        except Unreachable as error:
            logger.debug("runtime report failed: %s", error)
            return
        self._contact()
        if response.status >= 400:
            logger.warning("runtime report refused: %s %s", response.status, response.body)
