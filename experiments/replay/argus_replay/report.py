"""Human-readable attempt results (the JSON files are the machine-readable ones)."""

from __future__ import annotations

import json

LIMITS = (
    "Raw sensor replay is not evidence of adaptive mission performance, closed-loop "
    "reconnaissance success or full-inference resource fit. It needs no detector, depth, "
    "memory, VLM, fleet or final protocol, and it cannot dispatch a flight."
)


def _yes(v: bool | None) -> str:
    return {True: "**passed**", False: "**FAILED**", None: "n/a"}[v]


def record_markdown(r: dict) -> str:
    c = r.get("checks", {})
    a = c.get("a_flight_outcome_and_failsafes", {})
    b = c.get("b_no_simulator_freeze", {})
    cc = c.get("c_stopped_after_landing_or_idle", {})
    integrity = c.get("integrity", {})
    window = r["capture_window"]
    lines = [
        f"# Recording attempt {r['attempt_id']}",
        "",
        f"- Recording: `{r['recording_id']}` ({r['kind']}{', ' + r['label'] if r['label'] else ''})",
        f"- Verdict: **{r['verdict'].upper()}**",
        f"- Started: {r['started_utc']}; capture window "
        f"{(window['stop_request_wall_ns'] - window['start_wall_ns']) / 1e9:.1f} s "
        f"(recording start to stop request)",
        f"- Stop: {r['stop']['reason']}; recorder stopped by "
        f"{(r['stop'].get('recorder') or {}).get('signal')}",
        f"- Storage: {r['storage']['mode']}, {r['storage'].get('bag_bytes', 0) / 1e6:.1f} MB",
        f"- Flight: {r['flight']}",
        "",
        "| Check | Result | Detail |",
        "|---|---|---|",
        f"| Integrity (manifest, checksums, bag, calibration, required inputs) "
        f"| {_yes(integrity.get('ok'))} | "
        + "; ".join(f"{x['code']}: {x['detail']}" for x in integrity.get("refusals", [])[:5])
        + " |",
        f"| (a) flight outcome and PX4 failsafes | {_yes(a.get('passed'))} | "
        + "; ".join([a.get("outcome", ""), *a.get("reasons", [])])
        + " |",
        f"| (b) no simulator freeze in the capture window | {_yes(b.get('passed'))} | "
        f"max IMU arrival gap {b.get('max_imu_arrival_gap_s')} s "
        f"(limit {b.get('thresholds', {}).get('max_imu_arrival_gap_s')} s), mean real-time factor "
        f"{b.get('mean_real_time_factor')} (min "
        f"{b.get('thresholds', {}).get('min_mean_real_time_factor')}) |",
        f"| (c) stopped after landing / idle | {_yes(cc.get('passed'))} | {cc.get('reason', '')} |",
        "",
    ]
    post = b.get("post_stop_diagnostic") or {}
    if post.get("observed"):
        lines += [
            f"After the stop request (diagnostic only, from the {post['source']}): "
            f"{post['observed_s']} s observed, max IMU arrival gap "
            f"{post['max_imu_arrival_gap_s']} s, freeze seen: {post['freeze_seen']}.",
            "",
        ]
    if r.get("reasons"):
        lines += ["## Reasons", ""] + [f"- {x}" for x in r["reasons"]] + [""]
    lines += [
        "## Streams (diagnostic)",
        "",
        "```json",
        json.dumps(r.get("streams", {}), indent=2),
        "```",
        "",
        LIMITS,
        "",
    ]
    return "\n".join(lines)


def replay_markdown(r: dict) -> str:
    lines = [
        f"# Replay attempt {r['attempt_id']}",
        "",
        f"- Archive: `{r['archive']}`",
        f"- Recording: `{r.get('recording_id')}` (verdict {r.get('recording_verdict')})",
        f"- Status: **{r['status'].upper()}**",
        f"- Sink: {r['sink']}",
        f"- Pacing: {r['pacing']['mode']} (rate {r['pacing']['rate']}): {r['pacing']['note']}",
        f"- Buffer: {r['buffer']['policy']}; depth {r['buffer']['queue_depth']}",
    ]
    if r.get("diagnostic"):
        lines.append("- DIAGNOSTIC replay of a recording that is not accepted")
    if r["status"] == "refused":
        lines += ["", "## Refused", ""] + [
            f"- `{x['code']}`: {x['detail']}" for x in r.get("refusals", [])
        ]
    else:
        m, t = r["messages"], r["timing"]
        lines += [
            f"- Messages: {m['delivered']} delivered, {m['released']} released, "
            f"{m['planned']} planned",
            f"- Timing: {t['wall_s']} s wall for {t['source_span_s']} s of source time "
            f"(achieved rate {t['achieved_rate']}), max lateness {t['max_lateness_s']} s, "
            f"max queue depth {t['max_queue_depth_seen']}",
        ]
        if r.get("failure"):
            f = r["failure"]
            lines.append(f"- Failure: `{f['code']}`: {f['detail']}")
        if r.get("consumer_check"):
            c = r["consumer_check"]
            lines.append(
                f"- Controlled consumer versus the archive: "
                f"{'passed' if c['passed'] else 'FAILED'}: {c['matched_unique']}/{c['expected']} "
                f"capture identities with matching payload hash and source stamp, "
                f"{c['missing']} missing, {c['unexpected']} unexpected, "
                f"{c['duplicates']} duplicated"
            )
    lines += ["", LIMITS, ""]
    return "\n".join(lines)


def comparison_markdown(c: dict) -> str:
    lines = [
        f"# Replay comparison for recording {c['recording_id']}",
        "",
        f"- Result: **{'PASSED' if c['passed'] else 'FAILED'}**",
        f"- Identical capture identities, payload hashes and source stamps across attempts: "
        f"{c['identical_identities_hashes_and_stamps']}",
        "",
        "| Attempt | Sink | Status | vs archive | Identity digest | Wall s | Max lateness s |",
        "|---|---|---|---|---|---|---|",
    ]
    for a in c["attempts"]:
        v = a["versus_archive"]
        t = a.get("timing") or {}
        lines.append(
            f"| `{a['attempt_id']}` | {a['sink']} | {a['status']} | "
            f"{v['matched_unique']}/{v['expected']} matched, {v['missing']} missing, "
            f"{v['unexpected']} unexpected | `{a['identity_digest'][:23]}…` | "
            f"{t.get('wall_s')} | {t.get('max_lateness_s')} |"
        )
    lines += ["", c["note"], "", LIMITS, ""]
    return "\n".join(lines)
