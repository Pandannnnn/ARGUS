#!/usr/bin/env python3
"""M1-QA01 (#21) read-back for a console session: probes, export and a correlation table.

Run it against a running `sitl_executor.sh console` stack after the operator's session,
before the run is ended:

    python3 simulation/scripts/qa_readback.py --run-dir data/runs/exe01-console-<UTC> [--redeliver]

It signs in with the session's operator login from console.json and, for the active run (or
the newest one), it:
  1. optionally redelivers the newest feed line unchanged (--redeliver), followed by a probe
     line the poller must reject (source not allowlisted). Once that rejection appears (so the
     poller has read past the redelivered line), the run must still have the same reports and
     analyses;
  2. tries POST /dispatch on every rejected and every completed mission (both must be refused);
  3. downloads the run export and reads the executor trace in the run directory;
  4. writes <run>/qa/readback.md (correlation table and checks) and <run>/qa/run-export.json.

Its only writes to ARGUS are the refused dispatch attempts (and, with --redeliver, the
redelivered feed line plus one rejected probe line).
It never approves, rejects or dispatches anything that could fly. Standard library only.
"""

import argparse
import json
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TERMINAL = {"completed", "failed", "aborted"}
PROBE_SOURCE = "qa-readback-probe"
"""Not allowlisted by any monitor: the poller records the probe line as a rejection."""


def feed_items(feed: Path) -> list[dict]:
    """The session feed's parseable items, without qa_readback's own probe lines."""

    items = []
    for line in feed.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("source_id") != PROBE_SOURCE:
            items.append(item)
    return items


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/") + "/api/v1"
        self.token: str | None = None

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, Any]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(
            self.base + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def ok(self, method: str, path: str, body: dict | None = None) -> Any:
        status, reply = self.call(method, path, body)
        if status >= 300:
            raise RuntimeError(f"{method} {path} → {status} {reply}")
        return reply


def pick_run(api: Api) -> dict:
    runs = api.ok("GET", "/runs")
    active = [r for r in runs if r["status"] == "active"]
    return active[0] if active else max(runs, key=lambda r: r["created_at"])


def counts(api: Api, run_id: str) -> tuple[int, int]:
    reports = api.ok("GET", f"/reports?run_id={run_id}")
    analyses = api.ok("GET", f"/agent/analyses?run_id={run_id}")
    return len(reports), len(analyses)


def redeliver(api: Api, run_dir: Path, run_id: str, poll_s: float) -> dict:
    monitor = json.loads((run_dir / "monitor.json").read_text(encoding="utf-8"))
    feed = Path(monitor["feed_path"])
    content = feed.read_text(encoding="utf-8")
    lines = [
        line
        for line in content.splitlines()
        if line.strip() and PROBE_SOURCE not in line  # never redeliver an earlier probe
    ]
    if not lines:
        return {"done": False, "detail": "the session feed is empty"}
    before = counts(api, run_id)
    probe_id = f"probe-{int(time.time())}"
    probe = {
        "source_id": PROBE_SOURCE,
        "item_id": probe_id,
        "published_at": datetime.now(UTC).isoformat(),
        "zone_id": "demo-zone-a",
        "text": "qa_readback probe: must be rejected (source not allowlisted)",
    }
    with feed.open("a", encoding="utf-8") as handle:
        if content and not content.endswith("\n"):
            handle.write("\n")
        handle.write(lines[-1] + "\n")
        handle.write(json.dumps(probe) + "\n")
    # The probe comes after the redelivered line, so once its rejection is recorded the poller
    # has read the redelivered line too. Without it the count comparison proves nothing.
    seen = False
    deadline = time.monotonic() + max(30.0, 6 * poll_s)
    while time.monotonic() < deadline:
        rejected = api.ok("GET", f"/reports/rejections?run_id={run_id}")
        if any(r.get("item_id") == probe_id for r in rejected):
            seen = True
            break
        time.sleep(1)
    after = counts(api, run_id)
    item = json.loads(lines[-1])
    return {
        "done": True,
        "item": f"{item['source_id']}/{item['item_id']}",
        "probe_seen": seen,
        "reports": [before[0], after[0]],
        "analyses": [before[1], after[1]],
        "passed": seen and before == after,
    }


def full_missions(api: Api, run_id: str) -> list[dict]:
    """The list endpoint returns summaries; fetch each mission's full view."""

    summaries = api.ok("GET", f"/missions?run_id={run_id}")
    return [api.ok("GET", f"/missions/{m['mission_id']}") for m in summaries]


def probe_dispatch(api: Api, missions: list[dict]) -> list[dict]:
    probes = []
    for mission in missions:
        if mission["status"] not in ("rejected", "completed"):
            continue
        before = len(mission["executions"])
        status, reply = api.call(
            "POST",
            f"/missions/{mission['mission_id']}/dispatch",
            {"expected_revision": mission["current_revision"]},
        )
        after = len(api.ok("GET", f"/missions/{mission['mission_id']}")["executions"])
        probes.append(
            {
                "mission_id": mission["mission_id"],
                "mission_status": mission["status"],
                "http": status,
                "reason": reply.get("reason") if isinstance(reply, dict) else None,
                "detail": (reply.get("detail") if isinstance(reply, dict) else None) or "",
                "executions": [before, after],
                "passed": status == 409 and before == after,
            }
        )
    return probes


def trace_summary(run_dir: Path, execution_id: str) -> dict | None:
    trace = run_dir / "executor" / "executor-trace.jsonl"
    if not trace.exists():
        return None
    compact = execution_id.replace("-", "")
    rows = []
    after = None  # the first sample once the execution has ended (landed, disarmed, idle)
    for line in trace.open(encoding="utf-8"):
        row = json.loads(line)
        if (row.get("execution_id") or "").replace("-", "") == compact:
            rows.append(row)
        elif rows and after is None:
            after = row
    if not rows:
        return None
    up = [r["enu"][2] for r in rows if r.get("enu")]
    speed = sorted(r["speed_xy"] for r in rows if r.get("speed_xy") is not None)
    armed = [r for r in rows if r.get("armed")]
    last = after or rows[-1]
    return {
        "samples": len(rows),
        "phases": list(dict.fromkeys(r["phase"] for r in rows)),
        "max_up_m": round(max(up), 2) if up else None,
        "max_speed_xy": round(speed[-1], 2) if speed else None,
        "p95_speed_xy": round(speed[int(0.95 * (len(speed) - 1))], 2) if speed else None,
        "armed_s": round((armed[-1]["sim_ns"] - armed[0]["sim_ns"]) / 1e9, 1) if armed else 0,
        "end_enu": [round(v, 2) for v in last["enu"]] if last.get("enu") else None,
        "end_landed": last.get("landed"),
        "end_armed": last.get("armed"),
    }


def short(value: str | None) -> str:
    return value[:8] if value else "—"


def render(
    run: dict,
    export: dict,
    missions: list[dict],
    reports: list[dict],
    analyses: list[dict],
    probes: list[dict],
    redelivery: dict | None,
    traces: dict,
    feed: list[dict] | None = None,
    rejections: list[dict] | None = None,
) -> tuple[str, list[tuple[str, bool]]]:
    events = export["events"]
    lines = [
        f'# M1-QA01 read-back: run {short(run["run_id"])} "{run.get("label") or ""}"',
        "",
        f"Run status: {run['status']}; created {run['created_at']}; "
        f"{len(events)} events; {len(export['model_exchanges'])} model exchanges.",
        "",
        "## Reports",
        "",
        "| Report | Source/item | Published | Ingested | Text |",
        "|---|---|---|---|---|",
    ]
    for r in sorted(reports, key=lambda r: r["ingested_at"]):
        lines.append(
            f"| {short(r['report_id'])} | {r['source_id']}/{r['item_id']} | {r['published_at']} "
            f"| {r['ingested_at']} | {r['text'][:70]} |"
        )
    lines += [
        "",
        "## Analyses (OpenClaw)",
        "",
        "| Analysis | Status | Reports | Mission | Model | Turns |",
        "|---|---|---|---|---|---|",
    ]
    for a in sorted(analyses, key=lambda a: a.get("started_at") or ""):
        lines.append(
            f"| {short(a.get('analysis_id'))} | {a.get('status')} "
            f"| {', '.join(short(x) for x in a.get('report_ids', []))} "
            f"| {short(a.get('mission_id'))} | {a.get('model')} | {a.get('turns')} |"
        )
    lines += ["", "## Missions", ""]
    for m in sorted(missions, key=lambda m: m["created_at"]):
        lines.append(f"### Mission {short(m['mission_id'])}: {m['status']} ({m['origin']})")
        lines.append("")
        lines.append(
            f"- Source reports: {', '.join(short(x) for x in m['source_report_ids']) or '—'}"
        )
        lines.append(f"- Proposal: {short(m.get('proposal_id'))}; revision {m['current_revision']}")
        for d in m["decisions"]:
            lines.append(
                f"- Decision: {d['action']} on revision {d['expected_revision']} → {d['resulting_status']} "
                f"at {d['decided_at']}" + (f" — note: {d['note']}" if d.get("note") else "")
            )
        for e in m["executions"]:
            lines.append(
                f"- Execution {short(e['execution_id'])}: {e['state']}, approval {short(e['approval_id'])}, "
                f"plan {short(e['plan_id'])}, claims {e['claim_count']}"
            )
            summary = traces.get(e["execution_id"])
            if summary:
                lines.append(
                    f"  - Executor trace: {summary['samples']} samples, phases {' → '.join(summary['phases'])}, "
                    f"max height {summary['max_up_m']} m, speed max/p95 {summary['max_speed_xy']}/"
                    f"{summary['p95_speed_xy']} m/s, armed {summary['armed_s']} s (sim), end "
                    f"{summary['end_enu']} landed={summary['end_landed']} armed={summary['end_armed']}"
                )
        chain = [
            f"{ev['recorded_at'][11:19]} {ev['event_type']}"
            for ev in events
            if ev.get("mission_id") == m["mission_id"]
        ]
        if chain:
            lines.append("- Events: " + " → ".join(chain))
        lines.append("")

    checks: list[tuple[str, bool]] = []
    if feed is not None:
        # Every distinct item of the session feed became exactly one report (or was rejected),
        # and every report came from that feed.
        emitted = {(i.get("source_id"), i.get("item_id")) for i in feed}
        stored = Counter((r["source_id"], r["item_id"]) for r in reports)
        refused = {(r.get("source_id"), r.get("item_id")) for r in rejections or []}
        once = all(
            stored.get(k, 0) == 1 or (stored.get(k, 0) == 0 and k in refused) for k in emitted
        )
        checks.append(
            (
                f"each of the session feed's {len(emitted)} items became exactly one report "
                f"({sum(stored.values())} reports, {len(emitted & refused)} rejected)",
                once and set(stored) <= emitted,
            )
        )
    for m in missions:
        n = len(m["executions"])
        if m["status"] == "rejected":
            checks.append((f"rejected mission {short(m['mission_id'])} has no execution", n == 0))
        if m["status"] == "completed":
            checks.append(
                (f"completed mission {short(m['mission_id'])} has exactly one execution", n == 1)
            )
    for p in probes:
        checks.append(
            (
                f"dispatch on {p['mission_status']} mission {short(p['mission_id'])} refused "
                f"(HTTP {p['http']} {p['reason']}; executions {p['executions'][0]}→{p['executions'][1]})",
                p["passed"],
            )
        )
    if redelivery and redelivery.get("done"):
        checks.append(
            (
                f"redelivered {redelivery['item']}: poller read it "
                f"({'probe rejected' if redelivery['probe_seen'] else 'probe NOT seen'}), "
                f"reports {redelivery['reports'][0]}→{redelivery['reports'][1]}, "
                f"analyses {redelivery['analyses'][0]}→{redelivery['analyses'][1]}",
                redelivery["passed"],
            )
        )
    correlated = export["missions"]
    for m in missions:
        c = correlated.get(m["mission_id"])
        if m["executions"]:
            checks.append(
                (
                    f"export correlates mission {short(m['mission_id'])} with its approval and execution",
                    bool(c) and bool(c["approval_ids"]) and bool(c["execution_ids"]),
                )
            )
    lines += ["## Checks", ""]
    lines += [f"- {'PASS' if ok else 'FAIL'}: {text}" for text, ok in checks]
    return "\n".join(lines) + "\n", checks


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--redeliver", action="store_true")
    args = parser.parse_args()
    run_dir = args.run_dir.resolve()
    details = json.loads((run_dir / "console.json").read_text(encoding="utf-8"))
    api = Api(details["api_url"])
    api.token = api.ok(
        "POST", "/auth/login", {"username": details["username"], "password": details["password"]}
    )["token"]
    run = pick_run(api)
    run_id = run["run_id"]
    redelivery = None
    if args.redeliver:
        monitor = json.loads((run_dir / "monitor.json").read_text(encoding="utf-8"))
        redelivery = redeliver(api, run_dir, run_id, monitor.get("poll_interval_s", 5))
    probes = probe_dispatch(api, full_missions(api, run_id))
    missions = full_missions(api, run_id)
    reports = api.ok("GET", f"/reports?run_id={run_id}")
    rejections = api.ok("GET", f"/reports/rejections?run_id={run_id}")
    analyses = api.ok("GET", f"/agent/analyses?run_id={run_id}")
    export = api.ok("GET", f"/runs/{run_id}/export")
    monitor_file = run_dir / "monitor.json"
    feed = (
        feed_items(Path(json.loads(monitor_file.read_text(encoding="utf-8"))["feed_path"]))
        if monitor_file.exists()
        else None
    )
    traces = {
        e["execution_id"]: trace_summary(run_dir, e["execution_id"])
        for m in missions
        for e in m["executions"]
    }
    out = run_dir / "qa"
    out.mkdir(exist_ok=True)
    (out / "run-export.json").write_text(json.dumps(export, indent=2), encoding="utf-8")
    text, checks = render(
        run, export, missions, reports, analyses, probes, redelivery, traces, feed, rejections
    )
    (out / "readback.md").write_text(text, encoding="utf-8")
    print(text)
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
