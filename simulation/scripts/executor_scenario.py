"""Drive one M1-EXE01 SITL scenario against a running PX4 stack (called by sitl_executor.sh).

Runs a scratch backend whose database, keys and logs live in the run directory. Creates,
approves and dispatches a demo-zone-a mission as the operator, starts the ROS 2 executor
through a small TCP relay (so the ground link can be cut), applies the scenario and checks
the outcome. Writes timeline.jsonl, run-export.json and summary.json. Standard library only.

Scenarios:
  happy      fly the approved route → completed
  duplicate  kill the executor right after receipt, before takeoff, and restart it → the
             same execution completes; repeated claims return the same command
  restart    kill the executor mid-flight and restart it → it brings the UAV home, failed
  backend    mid-flight: cut the ground link, stop and restart the backend, restore the link
             → the route completes (complete policy), uncertain → completed
  abort      operator abort (return_home) mid-flight → home, aborted
  console    keep the whole stack up for the operator console (M1-UI01): the backend also
             runs the report monitor and the OpenClaw agent (ARGUS_OPENCLAW_TOKEN/MODEL from
             the environment), the operator signs in as operator/operator
             (ARGUS_CONSOLE_PASSWORD overrides the password), reports come from a feed of
             its own (<run>/feed.jsonl via <run>/monitor.json), and console.json says how
             to connect. Control files in <run>/control: `cut`/`restore` the ground link,
             `restart-executor` (written by sitl_executor.sh after the #73 watchdog
             restarted PX4 and Gazebo, whose sim clock starts again), `stop` to finish.
"""

import argparse
import json
import math
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_PORT = 8019
RELAY_PORT = 8020
LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}
CRUISE_M_S = 2.0
SPEED_TOLERANCE_M_S = 0.5
EXPECTED = {
    "happy": ("completed", None),
    "duplicate": ("completed", None),
    "restart": ("failed", "executor restarted mid-flight"),
    "backend": ("completed", None),
    "abort": ("aborted", None),
    "console": (None, None),
}


def log(message: str) -> None:
    print(f"[scenario] {time.strftime('%H:%M:%S')} {message}", flush=True)


# --- processes ------------------------------------------------------------------------------


class Proc:
    def __init__(self, name: str, command: list[str], env: dict, logfile: Path) -> None:
        self.name = name
        self.handle = logfile.open("ab")
        self.process = subprocess.Popen(
            command,
            cwd=ROOT,
            env=env,
            stdout=self.handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        log(f"started {name} (pid {self.process.pid})")

    def stop(self, sig: int = signal.SIGTERM, wait_s: float = 15.0) -> None:
        if self.process.poll() is None:
            try:
                os.killpg(self.process.pid, sig)
            except ProcessLookupError:
                pass
            try:
                self.process.wait(wait_s)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait(5)
        self.handle.close()
        log(f"stopped {name_sig(sig)} {self.name}")


def name_sig(sig: int) -> str:
    return signal.Signals(sig).name


def backend_env(run: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "AMENT_PREFIX_PATH")}
    return env | {
        "ARGUS_DATABASE_URL": f"sqlite:///{run / 'backend' / 'argus.db'}",
        "ARGUS_PRINCIPALS_FILE": str(run / "backend" / "principals.json"),
        "ARGUS_DATA_DIR": str(run / "backend" / "data"),
    }


def admin(env: dict, *args: str) -> str:
    result = subprocess.run(
        ["uv", "run", "--frozen", *args], cwd=ROOT, env=env, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"{args}: {result.stderr}")
    return result.stdout


def token(output: str) -> str:
    return next(line.split()[1] for line in output.splitlines() if line.startswith("token:"))


class Relay:
    """TCP relay from the executor to the backend; ``cut()`` simulates ground-link loss."""

    def __init__(self, listen: int, target: int) -> None:
        self.target = target
        self.open = True
        self.server = socket.create_server(("127.0.0.1", listen), reuse_port=True)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            client, _ = self.server.accept()
            if not self.open:
                client.close()
                continue
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client: socket.socket) -> None:
        try:
            upstream = socket.create_connection(("127.0.0.1", self.target), timeout=5)
        except OSError:
            client.close()
            return

        def pipe(a: socket.socket, b: socket.socket) -> None:
            try:
                while data := a.recv(65536):
                    b.sendall(data)
            except OSError:
                pass
            finally:
                for s in (a, b):
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

        threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
        pipe(upstream, client)

    def cut(self) -> None:
        self.open = False
        log("ground link CUT (executor ↛ backend)")

    def restore(self) -> None:
        self.open = True
        log("ground link restored")


# --- HTTP -----------------------------------------------------------------------------------


class Api:
    def __init__(self, port: int, operator: str) -> None:
        self.base = f"http://127.0.0.1:{port}/api/v1"
        self.operator = operator

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        request = urllib.request.Request(
            self.base + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Authorization": f"Bearer {self.operator}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def ok(self, method: str, path: str, body: dict | None = None) -> dict:
        status, reply = self.call(method, path, body)
        if status >= 300:
            raise RuntimeError(f"{method} {path} → {status} {reply}")
        return reply

    def up(self) -> bool:
        try:
            return self.call("GET", "/health")[0] == 200
        except (urllib.error.URLError, OSError):
            return False


def wait(what: str, check, timeout_s: float, every_s: float = 0.2):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            value = check()
        except (urllib.error.URLError, OSError, RuntimeError):
            value = None
        if value:
            return value
        time.sleep(every_s)
    raise TimeoutError(f"timed out waiting for {what}")


# --- scenario -------------------------------------------------------------------------------


class Scenario:
    def __init__(self, name: str, run: Path, namespace: str) -> None:
        self.name = name
        self.run = run
        self.namespace = namespace
        self.env = backend_env(run)
        (run / "backend").mkdir(parents=True, exist_ok=True)
        (run / "executor").mkdir(parents=True, exist_ok=True)
        self.timeline = (run / "timeline.jsonl").open("a", encoding="utf-8")
        self.backend: Proc | None = None
        self.executor: Proc | None = None
        self.executor_starts = 0
        self.notes: list[str] = []

    def note(self, text: str) -> None:
        self.notes.append(f"{time.strftime('%H:%M:%S')} {text}")
        log(text)

    def setup(self) -> None:
        admin(self.env, "alembic", "-c", "apps/backend/alembic.ini", "upgrade", "head")
        self.operator = token(
            admin(self.env, "argus-admin", "principals", "add", "--kind", "operator")
        )
        self.executor_key = token(
            admin(
                self.env, "argus-admin", "principals", "add", "--kind", "executor", "--uav", "uav-1"
            )
        )
        admin(
            self.env,
            "argus-admin",
            "uavs",
            "add",
            "uav-1",
            "--model",
            "gz_x500",
            "--namespace",
            "uav_1",
        )
        self.api = Api(BACKEND_PORT, self.operator)
        if self.name == "console":
            self.setup_console()
        self.start_backend()
        self.relay = Relay(RELAY_PORT, BACKEND_PORT)

    def setup_console(self) -> None:
        """Extra backend configuration for the operator console run."""

        agent = admin(self.env, "argus-admin", "principals", "add", "--kind", "agent")
        agent_id = next(
            line.split()[1] for line in agent.splitlines() if line.startswith("principal_id:")
        )
        operator_id = next(
            line.split()[0]
            for line in admin(self.env, "argus-admin", "principals", "list").splitlines()
            if " operator " in line
        )
        # A fixed local dev login (operator/operator) so the console sign-in is the same on
        # every run; ARGUS_CONSOLE_PASSWORD overrides it. Not for any shared deployment.
        self.console_password = os.environ.get("ARGUS_CONSOLE_PASSWORD", "operator")
        subprocess.run(
            [
                "uv",
                "run",
                "--frozen",
                "argus-admin",
                "principals",
                "set-password",
                "--name",
                "operator",
                "--principal-id",
                operator_id,
                "--password-stdin",
            ],
            cwd=ROOT,
            env=self.env,
            input=self.console_password + "\n",
            text=True,
            check=True,
            capture_output=True,
        )
        # Each console session polls its own feed inside the run directory, so a new session
        # never ingests reports emitted in earlier sessions. `reports emit` with this
        # ARGUS_REPORT_MONITOR (exported from console.json) appends to the same feed.
        monitor = json.loads((ROOT / "config/monitors/demo.json").read_text(encoding="utf-8"))
        feed = self.run / "feed.jsonl"
        feed.touch()
        monitor["feed_path"] = str(feed)
        monitor["note"] = "Console session copy of config/monitors/demo.json with a per-run feed."
        monitor_path = self.run / "monitor.json"
        monitor_path.write_text(json.dumps(monitor, indent=2) + "\n", encoding="utf-8")
        self.env |= {
            "ARGUS_REPORT_MONITOR": str(monitor_path),
            "ARGUS_AGENT_PRINCIPAL_ID": agent_id,
        }

    def start_backend(self) -> None:
        self.backend = Proc(
            "backend",
            [
                "uv",
                "run",
                "--frozen",
                "uvicorn",
                "argus_backend.app:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(BACKEND_PORT),
            ],
            self.env,
            self.run / "backend" / "backend.log",
        )
        wait("backend health", self.api.up, 60)

    def start_executor(self) -> None:
        self.executor_starts += 1
        env = dict(os.environ) | {"ARGUS_EXECUTOR_KEY": self.executor_key}
        self.executor = Proc(
            f"executor #{self.executor_starts}",
            [
                "ros2",
                "launch",
                "argus_executor",
                "executor.launch.py",
                "with_clock_bridge:=false",
                f"px4_namespace:={self.namespace}",
                "uav_id:=uav-1",
                f"api_url:=http://127.0.0.1:{RELAY_PORT}",
                f"journal_path:={self.run / 'executor' / 'journal.sqlite'}",
                f"run_dir:={self.run / 'executor'}",
            ],
            env,
            self.run / "executor" / f"executor-{self.executor_starts}.log",
        )

    def mission(self) -> dict:
        return self.api.ok("GET", f"/missions/{self.mission_id}")

    def execution(self) -> dict | None:
        if getattr(self, "mission_id", None) is None:
            return None  # console mode: missions are created from the dashboard
        executions = self.mission()["executions"]
        return executions[0] if executions else None

    def uav(self) -> dict:
        return self.api.ok("GET", "/fleet/uav-1")

    def sample(self) -> dict:
        record = {"wall": time.time()}
        try:
            execution = self.execution()
            uav = self.uav()
            record |= {
                "state": execution and execution["state"],
                "claims": execution and execution["claim_count"],
                "position": uav["position"],
                "speed": uav["speed_m_s"],
                "fresh": uav["fresh"],
                "armed": uav["armed"],
                "landed": uav["landed"],
                "mode": uav["flight_mode"],
            }
        except (urllib.error.URLError, OSError, RuntimeError) as error:
            record["error"] = str(error)[:200]
        self.timeline.write(json.dumps(record) + "\n")
        self.timeline.flush()
        return record

    def prepare(self) -> None:
        self.run_id = self.api.ok("POST", "/runs", {"label": f"exe01-{self.name}"})["run_id"]
        mission = self.api.ok(
            "POST",
            "/missions/manual",
            {
                "objective": f"M1-EXE01 SITL scenario {self.name}: survey demo zone A",
                "zone_id": "demo-zone-a",
                "uav_ids": ["uav-1"],
                "task_classes": ["zone_survey"],
                "limits": LIMITS,
                "interruption_policy": "complete_approved_route",
            },
        )
        self.mission_id = mission["mission_id"]
        revision = mission["revisions"][-1]
        self.api.ok(
            "POST",
            f"/missions/{self.mission_id}/approve",
            {"expected_revision": 1, "authorization_hash": revision["authorization_hash"]},
        )
        self.note(f"run {self.run_id}, mission {self.mission_id} approved")
        self.start_executor()
        wait("ready to dispatch", lambda: self.mission()["readiness"]["ready"], 180, 1.0)
        view = self.api.ok(
            "POST", f"/missions/{self.mission_id}/dispatch", {"expected_revision": 1}
        )
        self.execution_id = view["executions"][0]["execution_id"]
        self.note(f"dispatched execution {self.execution_id}")

    def airborne_away(self) -> bool:
        record = self.sample()
        position = record.get("position")
        return (
            record.get("state") == "started"
            and position is not None
            and math.hypot(position["east_m"], position["north_m"]) >= 6.0
        )

    def act(self) -> None:
        if self.name == "duplicate":
            wait("receipt", lambda: self.sample().get("state") == "received", 120, 0.05)
            record = self.sample()
            self.executor.stop(signal.SIGKILL)
            self.note(f"executor killed after receipt (armed={record.get('armed')})")
            time.sleep(3)
            self.start_executor()
        elif self.name == "restart":
            wait("mid-flight", self.airborne_away, 240)
            self.executor.stop(signal.SIGKILL)
            self.note("executor killed mid-flight")
            time.sleep(5)
            self.note(f"PX4 meanwhile: {self.sample()}")
            self.start_executor()
        elif self.name == "backend":
            wait("mid-flight", self.airborne_away, 240)
            self.relay.cut()
            time.sleep(8)
            self.note(f"backend view during the cut: {self.sample()}")
            self.backend.stop(signal.SIGTERM)
            time.sleep(5)
            self.start_backend()
            self.note(f"backend restarted: {self.sample()}")
            time.sleep(12)
            self.relay.restore()
        elif self.name == "abort":
            wait("mid-flight", self.airborne_away, 240)
            view = self.api.ok(
                "POST",
                f"/executions/{self.execution_id}/abort",
                {"action": "return_home", "note": "SITL abort scenario"},
            )
            self.note(f"abort requested: {view['abort']}")

    def finish(self) -> dict:
        def terminal():
            record = self.sample()
            return record if record.get("state") in ("completed", "failed", "aborted") else None

        final = wait("a terminal state", terminal, 480, 0.5)
        wait(
            "landed and disarmed",
            lambda: (r := self.sample()).get("landed") and r.get("armed") is False,
            60,
        )
        time.sleep(2)
        mission = self.mission()
        uav = self.uav()
        export = self.api.ok("GET", f"/runs/{self.run_id}/export")
        (self.run / "run-export.json").write_text(json.dumps(export, indent=2))
        (self.run / "mission.json").write_text(json.dumps(mission, indent=2))
        chain = [
            e["event_type"]
            for e in export["events"]
            if e["event_type"].startswith(("Mission", "Execution"))
        ]
        speeds = self.executor_speeds()
        state, reason = EXPECTED[self.name]
        execution = mission["executions"][0]
        position = uav["position"]
        home_m = math.hypot(position["east_m"], position["north_m"])
        checks = {
            "terminal_state": execution["state"] == state,
            "reason": reason is None or reason in (execution["outcome_detail"] or ""),
            "one_execution": len(mission["executions"]) == 1,
            "landed_disarmed": uav["landed"] is True and uav["armed"] is False,
            "home_within_1_5_m": home_m <= 1.5,
            "speed_within_cruise_plus_0_5": speeds["max_xy_m_s"]
            <= CRUISE_M_S + SPEED_TOLERANCE_M_S,
            "uav_released": uav["assigned_execution_id"] is None,
        }
        if self.name == "duplicate":
            checks["claimed_repeatedly"] = execution["claim_count"] >= 2
            # One first-time receipt; later ones only reconcile an uncertain state.
            first_receipts = [
                e
                for e in export["events"]
                if e["event_type"] == "ExecutionAccepted" and "reconciled_from" not in e["payload"]
            ]
            checks["receipt_once"] = len(first_receipts) == 1
        if self.name == "backend":
            checks["uncertain_then_reconciled"] = "ExecutionUncertain" in chain
        summary = {
            "scenario": self.name,
            "result": "passed" if all(checks.values()) else "failed",
            "checks": checks,
            "execution_id": self.execution_id,
            "run_id": self.run_id,
            "mission_id": self.mission_id,
            "final": {
                "state": execution["state"],
                "outcome_detail": execution["outcome_detail"],
                "claim_count": execution["claim_count"],
                "position": position,
                "distance_from_origin_m": round(home_m, 2),
            },
            "speed": speeds,
            "event_chain": chain,
            "executor_starts": self.executor_starts,
            "notes": self.notes,
            "last_sample": final,
        }
        (self.run / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        return summary

    def executor_speeds(self) -> dict:
        """Horizontal speed from PX4 local position while the executor commanded the flight."""

        values = []
        trace = self.run / "executor" / "executor-trace.jsonl"
        if trace.exists():
            for line in trace.read_text().splitlines():
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # a line cut short by a killed executor
                if record.get("phase") in ("fly", "return") and record.get("speed_xy") is not None:
                    values.append(record["speed_xy"])
        values.sort()
        return {
            "samples": len(values),
            "max_xy_m_s": round(values[-1], 3) if values else 0.0,
            "p95_xy_m_s": round(values[int(0.95 * (len(values) - 1))], 3) if values else 0.0,
        }

    def console(self) -> None:
        """Serve the stack until <run>/control/stop exists; obey cut/restore requests."""

        control = self.run / "control"
        control.mkdir(exist_ok=True)
        self.start_executor()
        wait("executor telemetry", lambda: self.uav()["fresh"], 180, 1.0)
        details = {
            "api_url": f"http://127.0.0.1:{BACKEND_PORT}",
            "username": "operator",
            "password": self.console_password,
            "env": {
                k: self.env[k]
                for k in ("ARGUS_DATABASE_URL", "ARGUS_PRINCIPALS_FILE", "ARGUS_REPORT_MONITOR")
            },
        }
        path = self.run / "console.json"
        path.write_text(json.dumps(details, indent=2))
        path.chmod(0o600)
        self.note("console stack ready")
        while not (control / "stop").exists():
            for name, act in (("cut", self.relay.cut), ("restore", self.relay.restore)):
                request = control / name
                if request.exists():
                    request.unlink()
                    act()
            request = control / "restart-executor"
            if request.exists():
                self.restart_executor_after_px4_restart()
                request.unlink()
            self.sample()
            time.sleep(0.5)
        self.note("console stop requested")

    def restart_executor_after_px4_restart(self) -> None:
        """#73: a restarted Gazebo restarts the sim clock the executor's timers run on."""

        self.note("PX4 restarted; restarting the executor")
        if self.executor is not None and self.executor.process.poll() is None:
            self.executor.stop(signal.SIGTERM)
        self.start_executor()
        wait("executor telemetry", lambda: self.uav()["fresh"], 180, 1.0)
        self.note("executor restarted after the PX4 restart")

    def teardown(self) -> None:
        for proc in (self.executor, self.backend):
            if proc is not None and proc.process.poll() is None:
                proc.stop(signal.SIGTERM)
        self.timeline.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=sorted(EXPECTED), required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--namespace", default="/uav_1")
    args = parser.parse_args()
    scenario = Scenario(args.scenario, args.run, args.namespace)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        scenario.setup()
        if args.scenario == "console":
            scenario.console()
            return 0
        scenario.prepare()
        scenario.act()
        summary = scenario.finish()
    finally:
        scenario.teardown()
    log(f"RESULT {summary['result']}: {json.dumps(summary['checks'])}")
    return 0 if summary["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
