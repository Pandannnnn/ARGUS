#!/usr/bin/env python3
"""#73: restart a stalled PX4 SITL between flights. Standard library only; simulation only.

    python3 simulation/scripts/px4_watchdog.py --run <run dir> --px4-rootfs <dir> --px4-bin <dir>

PX4 SITL's interval-scheduled work items can stall (the battery and power simulators stop), after
which PX4 reports `Battery unhealthy` and refuses to arm again. This watchdog polls PX4 every few
seconds. When battery_status has been stale for longer than --stale-after on two consecutive polls
**and** the vehicle is landed and disarmed **and** the executor is idle with no execution, it:

  1. captures PX4's state into <run>/px4-restarts/<n>/ (battery_status, work queues, perf, the
     px4 process's thread states, the reason);
  2. writes <run>/control/px4-restart, which sitl_executor.sh turns into a restart of PX4 and
     Gazebo followed by an executor restart (the executor resumes from its journal);
  3. waits for the request to be consumed and for battery_status to be fresh again.

A stall while the vehicle is flying is only logged: PX4's own failsafe lands the vehicle, and the
restart happens after landing. If a restart does not bring battery_status back, the watchdog stops
requesting restarts for the rest of the run and only logs, leaving the stack for a human. Every observation that matters goes to <run>/px4-watchdog.jsonl.
"""

import argparse
import json
import math
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

AGE = re.compile(r"timestamp:\s*\d+\s*\(([\d.]+) seconds ago\)")
LANDED = re.compile(r"^\s*landed:\s*(True|False)", re.M)
ARMING = re.compile(r"^\s*arming_state:\s*(\d+)", re.M)
ARMING_STATE_ARMED = 2


@dataclass(frozen=True)
class Snapshot:
    battery_age_s: float | None
    landed: bool | None
    armed: bool | None
    executor_idle: bool

    def record(self) -> dict:
        """Strict-JSON fields: a never-published battery is written as a flag, not Infinity."""

        never = self.battery_age_s == math.inf
        return {
            "battery_age_s": None if never else self.battery_age_s,
            "battery_never_published": never,
            "landed": self.landed,
            "armed": self.armed,
            "executor_idle": self.executor_idle,
        }


def parse_age(text: str) -> float | None:
    """Seconds since the newest message; inf when PX4 answers that it was never published
    (a stopped publisher); None when PX4 did not answer."""

    match = AGE.search(text)
    if match:
        return float(match.group(1))
    return math.inf if "never published" in text else None


def parse_landed(text: str) -> bool | None:
    match = LANDED.search(text)
    return None if match is None else match.group(1) == "True"


def parse_armed(text: str) -> bool | None:
    match = ARMING.search(text)
    return None if match is None else int(match.group(1)) == ARMING_STATE_ARMED


def executor_idle(trace: Path) -> bool:
    """Idle when the executor's newest trace row has no execution and the idle phase."""

    try:
        with trace.open("rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - 4096))
            last = handle.read().decode(errors="ignore").strip().splitlines()[-1]
        row = json.loads(last)
    except (OSError, IndexError, ValueError):
        return False
    return row.get("phase") == "idle" and row.get("execution_id") is None


def decide(snapshot: Snapshot, stale_after_s: float) -> str:
    """'ok', 'stall_in_flight' (wait for landing) or 'restart'."""

    if snapshot.battery_age_s is None or snapshot.battery_age_s <= stale_after_s:
        return "ok"
    if snapshot.landed and snapshot.armed is False and snapshot.executor_idle:
        return "restart"
    return "stall_in_flight"


def should_restart(verdict: str, previous: str, restarts_disabled: bool) -> bool:
    """Restart on a 'restart' verdict seen on two consecutive polls, unless an earlier restart
    failed to recover (then restarting again would only loop)."""

    return verdict == "restart" and previous == "restart" and not restarts_disabled


class Px4:
    def __init__(self, rootfs: Path, bindir: Path) -> None:
        self.rootfs, self.bindir = rootfs, bindir

    def run(self, *args: str, timeout: float = 15) -> str:
        try:
            return subprocess.run(
                [str(self.bindir / args[0]), *args[1:]],
                cwd=self.rootfs,
                capture_output=True,
                text=True,
                timeout=timeout,
            ).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def snapshot(self, trace: Path) -> Snapshot:
        return Snapshot(
            battery_age_s=parse_age(self.run("px4-listener", "battery_status")),
            landed=parse_landed(self.run("px4-listener", "vehicle_land_detected")),
            armed=parse_armed(self.run("px4-listener", "vehicle_status")),
            executor_idle=executor_idle(trace),
        )

    def pid(self) -> int | None:
        out = subprocess.run(
            ["pgrep", "-f", f"bin/px4 -d -w {self.rootfs}"], capture_output=True, text=True
        ).stdout
        pids = [int(p) for p in out.split()]
        return min(pids) if pids else None

    def capture(self, where: Path, snapshot: Snapshot, reason: str) -> None:
        where.mkdir(parents=True, exist_ok=True)
        for name, args in (
            ("battery_status.txt", ("px4-listener", "battery_status")),
            ("system_power.txt", ("px4-listener", "system_power")),
            ("work_queue.txt", ("px4-work_queue", "status")),
            ("perf.txt", ("px4-perf",)),
        ):
            (where / name).write_text(self.run(*args), encoding="utf-8")
        pid = self.pid()
        threads = []
        if pid is not None:
            for task in sorted(Path(f"/proc/{pid}/task").glob("*")):
                try:
                    comm = (task / "comm").read_text().strip()
                    stat = (task / "stat").read_text()
                    fields = stat[stat.rindex(")") + 2 :].split()
                    wchan = (task / "wchan").read_text().strip()
                except OSError:
                    continue
                threads.append(
                    {
                        "tid": int(task.name),
                        "comm": comm,
                        "state": fields[0],
                        "utime": int(fields[11]),
                        "stime": int(fields[12]),
                        "wchan": wchan,
                    }
                )
        (where / "threads.json").write_text(json.dumps(threads, indent=2), encoding="utf-8")
        (where / "reason.json").write_text(
            json.dumps(
                {"reason": reason, "pid": pid, **snapshot.record(), "wall": time.time()}, indent=2
            ),
            encoding="utf-8",
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--px4-rootfs", type=Path, required=True)
    parser.add_argument("--px4-bin", type=Path, required=True)
    parser.add_argument("--interval", type=float, default=3.0)
    parser.add_argument("--stale-after", type=float, default=5.0)
    parser.add_argument("--recovery-timeout", type=float, default=300.0)
    args = parser.parse_args()
    px4 = Px4(args.px4_rootfs, args.px4_bin)
    trace = args.run / "executor" / "executor-trace.jsonl"
    request = args.run / "control" / "px4-restart"
    log = (args.run / "px4-watchdog.jsonl").open("a", encoding="utf-8")

    def note(event: str, **fields) -> None:
        log.write(json.dumps({"wall": time.time(), "event": event, **fields}) + "\n")
        log.flush()

    note("started", stale_after_s=args.stale_after)
    restarts, previous, stall_logged, disabled = 0, "ok", False, False
    while True:
        time.sleep(args.interval)
        snapshot = px4.snapshot(trace)
        verdict = decide(snapshot, args.stale_after)
        if verdict == "stall_in_flight" and not stall_logged:
            note("stall_in_flight", **snapshot.record())
            stall_logged = True
        if verdict == "restart" and previous == "restart" and disabled and not stall_logged:
            note("stall_not_restarted", **snapshot.record())
            stall_logged = True
        if should_restart(verdict, previous, disabled):
            restarts += 1
            where = args.run / "px4-restarts" / f"{restarts:02d}"
            px4.capture(where, snapshot, "battery_status stale while landed, disarmed and idle")
            note("restart_requested", n=restarts, evidence=str(where), **snapshot.record())
            request.parent.mkdir(exist_ok=True)
            request.write_text(json.dumps({"n": restarts}), encoding="utf-8")
            deadline = time.monotonic() + args.recovery_timeout
            while request.exists() and time.monotonic() < deadline:
                time.sleep(1)
            while time.monotonic() < deadline:
                age = parse_age(px4.run("px4-listener", "battery_status"))
                if age is not None and age < 1.0:
                    break
                time.sleep(2)
            recovered = not request.exists() and time.monotonic() < deadline
            note("recovered" if recovered else "recovery_timed_out", n=restarts)
            if not recovered:
                disabled = True
                note("restarts_disabled", reason="restart did not bring battery_status back")
            verdict, stall_logged = "ok", False
        if verdict == "ok":
            stall_logged = False
        previous = verdict


if __name__ == "__main__":
    raise SystemExit(main())
