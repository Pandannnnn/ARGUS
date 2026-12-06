"""Acceptance checks for an actual Gazebo recording (#89 amendment, 2026-12-05).

(a) flight outcome and PX4 failsafes, or that no flight was dispatched;
(b) no simulator freeze inside the capture window (recording start to the stop request): no IMU
    wall-clock arrival gap above 0.5 s and a mean real-time factor of at least 0.9;
(c) the recorder stopped only after landing, or with the vehicle idle in a no-flight recording.

A simulator freeze cannot be seen in simulation timestamps (simulation time stops too). It shows as
wall-clock arrival time advancing without simulation time, so (b) compares the recorder's wall
receive time of each IMU sample with the sample's simulation stamp. Thresholds are parameters and
are written into every result, so evidence can tune them; acceptance is never relaxed silently.
"""

from __future__ import annotations

import bisect
import statistics
from dataclasses import dataclass

NS = 1_000_000_000

THRESHOLDS = {
    "max_imu_arrival_gap_s": 0.5,
    "min_mean_real_time_factor": 0.9,
    "startup_allowance_s": 5.0,
    "max_vehicle_state_age_s": 2.0,
}
"""(b)'s two contract thresholds, plus two ARGUS bounds that only make checks stricter:
startup_allowance_s bounds recorder start → first IMU arrival (DDS discovery, not a freeze);
max_vehicle_state_age_s bounds how old the vehicle state behind (c) may be at the stop request."""


@dataclass(frozen=True)
class Arrival:
    recv_ns: int  # recorder wall-clock receive time
    stamp_ns: int  # simulation time in the message header
    pub_ns: int = 0  # publisher's wall-clock send time (0 if unknown)


@dataclass(frozen=True)
class ClockStep:
    """A step of the wall clock against the monotonic clock, seen during capture.

    On the WSL2 reference machine the VM clock drifts ~4 % slow and systemd-timesyncd steps it
    ~1.25 s every 32 s, sometimes backward too. Recorder arrival times are wall-clock times, so an
    uncorrected step reads as a gap with no simulation progress (a fake freeze) or as arrivals out
    of order. ``wall_before_ns`` is the last wall time seen before the step, ``delta_ns`` the step
    (positive: the wall clock jumped forward) and ``mono_ns`` the monotonic time it was seen."""

    wall_before_ns: int
    delta_ns: int
    mono_ns: int = 0

    def as_dict(self) -> dict:
        return {
            "wall_before_ns": self.wall_before_ns,
            "delta_ns": self.delta_ns,
            "mono_ns": self.mono_ns,
        }


def steady_at(wall_ns: int, mono_ns: int, steps: list[ClockStep]) -> int:
    """A wall time whose monotonic time is known, with every earlier step removed."""

    return wall_ns - sum(s.delta_ns for s in steps if s.mono_ns <= mono_ns)


def steady_arrivals(arrivals: list[Arrival], steps: list[ClockStep]) -> list[Arrival]:
    """Arrivals in receive order (as recorded), with every clock step before each removed.

    A forward step is crossed when an arrival reads at least ``wall_before + delta``; a backward
    step when the arrival time drops by more than half the step."""

    if not steps:
        return arrivals
    pending = sorted(steps, key=lambda s: s.mono_ns)
    out, offset, k, last = [], 0, 0, None
    for a in arrivals:
        while k < len(pending):
            s = pending[k]
            forward = s.delta_ns > 0 and a.recv_ns >= s.wall_before_ns + s.delta_ns
            backward = s.delta_ns < 0 and last is not None and a.recv_ns < last + s.delta_ns // 2
            if not (forward or backward):
                break
            offset += s.delta_ns
            k += 1
        out.append(Arrival(a.recv_ns - offset, a.stamp_ns, a.pub_ns))
        last = a.recv_ns
    return out


def _gaps(arrivals: list[Arrival]) -> list[tuple[float, Arrival, Arrival]]:
    return [
        ((b.recv_ns - a.recv_ns) / NS, a, b) for a, b in zip(arrivals, arrivals[1:], strict=False)
    ]


def _rtf(arrivals: list[Arrival]) -> float | None:
    if len(arrivals) < 2:
        return None
    wall = arrivals[-1].recv_ns - arrivals[0].recv_ns
    return (arrivals[-1].stamp_ns - arrivals[0].stamp_ns) / wall if wall > 0 else None


def _windowed_rtf(arrivals: list[Arrival], window_s: float = 1.0) -> float | None:
    """Lowest real-time factor over consecutive ~1 s wall windows (diagnostic)."""

    low = None
    start = 0
    for i, a in enumerate(arrivals):
        if (a.recv_ns - arrivals[start].recv_ns) / NS >= window_s:
            r = _rtf(arrivals[start : i + 1])
            if r is not None:
                low = r if low is None else min(low, r)
            start = i
    return low


def _worst_gap(arrivals: list[Arrival]) -> dict | None:
    gaps = _gaps(arrivals)
    if not gaps:
        return None
    gap, a, b = max(gaps, key=lambda g: g[0])
    sim = (b.stamp_ns - a.stamp_ns) / NS
    pub = (b.pub_ns - a.pub_ns) / NS if a.pub_ns and b.pub_ns else None
    if pub is None:
        cause = "unknown (no publish times)"
    elif pub >= 0.5 * gap:
        cause = "the publisher stopped sending (simulator or bridge)"
    else:
        cause = "the recorder stalled while the publisher kept sending"
    return {
        "gap_s": round(gap, 4),
        "sim_advance_s": round(sim, 4),
        "publisher_gap_s": None if pub is None else round(pub, 4),
        "after_recv_ns": a.recv_ns,
        "likely_cause": cause,
    }


def freeze_check(
    imu: list[Arrival],
    start_ns: int,
    stop_ns: int,
    thresholds: dict = THRESHOLDS,
    sentinel: list[Arrival] | None = None,
    observe_end_ns: int | None = None,
    clock_steps: list[ClockStep] | None = None,
    steady_window: tuple[int, int, int | None] | None = None,
) -> dict:
    """Check (b) on the recording's own IMU arrivals; later arrivals are diagnostics only.

    ``observe_end_ns`` is when post-stop observation ended (the sentinel's stop), so a freeze that
    lasts until then still shows in the diagnostic. Arrivals (in receive order) are first
    corrected for wall-clock steps seen during capture (``clock_steps``); ``steady_window`` is
    the capture window's start, stop request and observation end on the same corrected base."""

    steps = clock_steps or []
    clock = {
        "arrival_time_base": "wall clock corrected for steps" if steps else "wall clock",
        "steps": len(steps),
        "forward_step_total_s": round(sum(s.delta_ns for s in steps if s.delta_ns > 0) / NS, 3),
        "backward_step_total_s": round(sum(s.delta_ns for s in steps if s.delta_ns < 0) / NS, 3),
    }
    if steps:
        imu = steady_arrivals(imu, steps)
        sentinel = steady_arrivals(sentinel, steps) if sentinel else sentinel
        if steady_window is not None:
            start_ns, stop_ns, observe_end_ns = steady_window
    imu = sorted(imu, key=lambda a: a.recv_ns)
    inside = [a for a in imu if start_ns <= a.recv_ns <= stop_ns]
    max_gap_allowed = thresholds["max_imu_arrival_gap_s"]
    min_rtf = thresholds["min_mean_real_time_factor"]
    result: dict = {
        "clock": clock,
        "thresholds": {
            "max_imu_arrival_gap_s": max_gap_allowed,
            "min_mean_real_time_factor": min_rtf,
            "startup_allowance_s": thresholds["startup_allowance_s"],
        },
        "capture_window": {
            "start_wall_ns": start_ns,
            "stop_request_wall_ns": stop_ns,
            "seconds": round((stop_ns - start_ns) / NS, 3),
        },
        "imu_arrivals_in_window": len(inside),
    }
    if len(inside) < 2:
        result |= {"passed": False, "reason": "fewer than two IMU arrivals in the capture window"}
        return result
    gaps = [g for g, _, _ in _gaps(inside)]
    leading = (inside[0].recv_ns - start_ns) / NS
    trailing = (stop_ns - inside[-1].recv_ns) / NS
    max_gap = max(gaps + [trailing])
    rtf = _rtf(inside)
    sim_steps = [(b.stamp_ns - a.stamp_ns) / NS for a, b in zip(inside, inside[1:], strict=False)]
    reasons = []
    if max_gap > max_gap_allowed:
        reasons.append(f"IMU arrival gap {max_gap:.3f} s > {max_gap_allowed} s")
    if rtf is None or rtf < min_rtf:
        reasons.append(f"mean real-time factor {rtf} < {min_rtf}")
    if leading > thresholds["startup_allowance_s"]:
        reasons.append(
            f"first IMU arrival {leading:.3f} s after recording start "
            f"> {thresholds['startup_allowance_s']} s"
        )
    if any(s <= 0 for s in sim_steps):
        reasons.append("IMU simulation stamps are not strictly increasing in arrival order")
    result |= {
        "passed": not reasons,
        "reasons": reasons,
        "max_imu_arrival_gap_s": round(max_gap, 4),
        "trailing_gap_to_stop_request_s": round(trailing, 4),
        "first_imu_arrival_after_start_s": round(leading, 4),
        "mean_real_time_factor": None if rtf is None else round(rtf, 4),
        "lowest_1s_real_time_factor": _round(_windowed_rtf(inside)),
        "worst_gap": _worst_gap(inside),
        "max_imu_sim_step_s": round(max(sim_steps), 4),
        "imu_arrivals_after_stop_request": len(imu) - len(inside) - _before(imu, start_ns),
    }
    result["post_stop_diagnostic"] = post_stop(
        imu, sentinel, stop_ns, max_gap_allowed, observe_end_ns
    )
    return result


def _before(arrivals: list[Arrival], start_ns: int) -> int:
    return bisect.bisect_left([a.recv_ns for a in arrivals], start_ns)


def _round(v: float | None) -> float | None:
    return None if v is None else round(v, 4)


def post_stop(
    imu: list[Arrival],
    sentinel: list[Arrival] | None,
    stop_ns: int,
    max_gap: float,
    observe_end_ns: int | None = None,
) -> dict:
    """What happened after the stop request (e.g. a freeze when the recorder disconnects).

    Retained as a diagnostic only, never part of (b)'s verdict."""

    source = "sentinel" if sentinel else "recording"
    arrivals = sorted(sentinel or imu, key=lambda a: a.recv_ns)
    tail = [a for a in arrivals if a.recv_ns >= stop_ns]
    before = [a for a in arrivals if a.recv_ns < stop_ns]
    if before:
        tail = before[-1:] + tail
    if len(tail) < 2:
        return {"source": source, "observed": False, "imu_arrivals": len(tail)}
    gaps = [g for g, _, _ in _gaps(tail)]
    end = max(observe_end_ns or 0, tail[-1].recv_ns)
    gaps.append((end - tail[-1].recv_ns) / NS)  # silence until observation ended
    return {
        "source": source,
        "observed": True,
        "imu_arrivals": len(tail),
        "observed_s": round((end - stop_ns) / NS, 3),
        "silent_at_end_s": round((end - tail[-1].recv_ns) / NS, 3),
        "max_imu_arrival_gap_s": round(max(gaps), 4),
        "freeze_seen": max(gaps) > max_gap,
        "real_time_factor": _round(_rtf(tail)),
        "worst_gap": _worst_gap(tail),
        "note": "after the stop request: diagnostic only; an IMU that stops for good can also "
        "mean the stack was torn down",
    }


TERMINAL_STATES = ("completed", "failed", "aborted")


def stop_check(samples: list[dict], start_ns: int, stop_ns: int, flight: str, max_age_s: float):
    """Check (c) from the executor scenario's vehicle samples (timeline.jsonl).

    ``flight`` is "dispatched" or "none"."""

    def wall_ns(s: dict) -> int:
        return int(s["wall"] * NS)

    usable = [s for s in samples if "armed" in s and "landed" in s and wall_ns(s) <= stop_ns]
    result: dict = {"flight": flight, "vehicle_samples_before_stop": len(usable)}
    if not usable:
        return result | {"passed": False, "reason": "no vehicle state samples before the stop"}
    last = usable[-1]
    age = (stop_ns - wall_ns(last)) / NS
    result["last_sample"] = {
        "age_at_stop_request_s": round(age, 3),
        "armed": last["armed"],
        "landed": last["landed"],
        "mode": last.get("mode"),
        "state": last.get("state"),
    }
    # The scenario stops sampling once its execution is terminal. A final sample that already says
    # terminal, landed and disarmed cannot go stale in a one-flight recording; any other sample
    # must be fresh at the stop.
    final = (
        flight == "dispatched"
        and last.get("state") in TERMINAL_STATES
        and last["landed"] is True
        and last["armed"] is False
    )
    result["last_sample"]["terminal_landed_disarmed"] = final
    if age > max_age_s and not final:
        return result | {"passed": False, "reason": f"vehicle state {age:.1f} s old at the stop"}
    window = [s for s in usable if wall_ns(s) >= start_ns]
    if flight == "none":
        armed = [s for s in window if s["armed"] or not s["landed"]]
        ok = bool(window) and not armed
        return result | {
            "passed": ok,
            "samples_in_window": len(window),
            "reason": "vehicle idle (disarmed, landed) throughout the capture window"
            if ok
            else "the vehicle was armed or airborne during a no-flight recording",
        }
    armed = [s for s in window if s["armed"]]
    if not armed:
        return result | {"passed": False, "reason": "no armed sample during the capture window"}
    after = [s for s in usable if wall_ns(s) > wall_ns(armed[-1])]
    landed_since = after[0]["wall"] if after else None
    ok = bool(after) and all(s["landed"] and s["armed"] is False for s in after)
    return result | {
        "passed": ok and last["landed"] is True and last["armed"] is False,
        "last_armed_wall": armed[-1]["wall"],
        "landed_disarmed_since_wall": landed_since,
        "reason": "stopped after landing and disarming"
        if ok
        else "the vehicle had not landed and disarmed when the recorder was stopped",
    }


def flight_check(
    flight: str,
    ulogs: list[dict],
    samples: list[dict],
    start_ns: int,
    stop_ns: int,
    executor: dict | None,
) -> dict:
    """Check (a): flight outcome and PX4 failsafes, or that no flight was dispatched."""

    flights = [u for u in ulogs if u.get("flight")]
    errors = [u for u in ulogs if u.get("error")]
    result: dict = {"flight": flight, "ulogs": ulogs, "executor_outcome": executor}
    window = [s for s in samples if start_ns <= int(s.get("wall", 0) * NS) <= stop_ns]
    armed = any(s.get("armed") for s in window)
    if flight == "none":
        reasons = []
        if flights:
            reasons.append("a PX4 flight log was written during a no-flight recording")
        if armed:
            reasons.append("the vehicle armed during a no-flight recording")
        if not samples:
            reasons.append("no vehicle state samples to show that nothing was dispatched")
        return result | {
            "passed": not reasons,
            "outcome": "no flight dispatched" if not reasons else "flight during recording",
            "reasons": reasons,
        }
    reasons = []
    if errors:
        reasons.append("a PX4 ulog could not be read")
    if not flights:
        reasons.append("no PX4 flight log overlaps the capture window")
    for u in flights:
        if u.get("failsafe"):
            reasons.append(
                f"PX4 failsafe in {u['ulog']}: "
                + (", ".join(u.get("flags_during_failsafe") or []) or "flags not captured")
            )
        if u.get("flight_termination"):
            reasons.append(f"PX4 flight termination in {u['ulog']}")
    if executor and executor.get("result") not in (None, "passed"):
        reasons.append(f"executor scenario result {executor.get('result')}")
    return result | {
        "passed": not reasons,
        "outcome": "flight without PX4 failsafe" if not reasons else "flight failed",
        "reasons": reasons,
    }


# --- stream diagnostics (as in check_stereo_stream.py, from the index) ------------------------


def rate(stamps: list[int]) -> dict:
    gaps = [(b - a) / NS for a, b in zip(stamps, stamps[1:], strict=False)]
    if not gaps:
        return {"samples": len(stamps)}
    return {
        "samples": len(stamps),
        "rate_hz": round(1 / statistics.mean(gaps), 3) if statistics.mean(gaps) > 0 else None,
        "max_gap_s": round(max(gaps), 6),
        "monotonic": all(g > 0 for g in gaps),
    }


def brackets(imu: list[int], stamp: int, window: float) -> bool:
    """An IMU sample at or before ``stamp`` and one at or after it, each within ``window`` ns."""

    after = bisect.bisect_left(imu, stamp)
    before = bisect.bisect_right(imu, stamp) - 1
    return (
        before >= 0
        and stamp - imu[before] <= window
        and after < len(imu)
        and imu[after] - stamp <= window
    )


def stream_diagnostics(stamps: dict[str, list[int]], calibration: dict) -> dict:
    """Rates, stereo pairing and IMU bracketing (reported; the verdict is (a)-(c) + integrity)."""

    left = sorted(stamps.get("left_image", []))
    right = sorted(stamps.get("right_image", []))
    imu = sorted(stamps.get("imu", []))
    paired = sorted(set(left) & set(right))
    covered = [s for s in paired if imu and imu[0] <= s <= imu[-1]]
    imu_rate = calibration.get("rates_hz", {}).get("imu", 200)
    window = 2 * NS / imu_rate
    bracketed = sum(1 for s in covered if brackets(imu, s, window))
    return {
        "left_image": rate(left),
        "right_image": rate(right),
        "imu": rate(imu),
        "clock": rate(sorted(stamps.get("clock", []))),
        "stereo_pairs_identical_stamps": len(paired),
        "images_bracketed_by_imu_within_two_periods": f"{bracketed}/{len(covered)}",
        "expected_rates_hz": calibration.get("rates_hz"),
    }
