"""OpenClaw analyses with a controlled OpenResponses adapter (M1-AGT01).

These are contract and failure checks with scripted model responses, not evidence that the
real OpenClaw gateway or provider works (see docs/evidence/m1-agt01.md for that).
"""

import json
import socket
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import pytest
from argus_backend.app import create_app
from argus_backend.features.agent.analysis import AgentRunner
from argus_backend.features.reports.models import Report
from argus_backend.features.runs.recording import active_run
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.integrations.openclaw import OpenClawClient, ProviderError
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient

T0 = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)
LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}


# --- scripted OpenClaw -----------------------------------------------------------------------


def call(name, arguments=None, call_id=None):
    return {
        "type": "function_call",
        "id": f"fc_{uuid4().hex[:8]}",
        "call_id": call_id or f"call_{uuid4().hex[:8]}",
        "name": name,
        "arguments": json.dumps(arguments or {}),
    }


def text(words):
    return {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": words}],
    }


def refusal(words):
    return {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "refusal", "refusal": words}],
    }


def response(*items, status="completed"):
    return {"id": f"resp_{uuid4().hex[:8]}", "status": status, "output": list(items)}


class FakeOpenClaw:
    """Answers each turn from a script: a response dict, a ProviderError, or a callable."""

    model = "openai/test-model"

    def __init__(self, *script, forwards_tools=True):
        self.script = list(script)
        self.bodies: list[dict] = []
        self.checks: list[dict] = []
        self.forwards_tools = forwards_tools

    def respond(self, body, timeout_s):
        if any(tool.get("name") == "argus_tool_check" for tool in body.get("tools", [])):
            # The runner's tool passthrough check (features/agent/toolcheck.py).
            self.checks.append(body)
            if not self.forwards_tools:
                return response(text("I can't call that tool; it isn't available."))
            nonce = body["input"][0]["content"].split("nonce '")[1].split("'")[0]
            return response(call("argus_tool_check", {"nonce": nonce}))
        self.bodies.append(json.loads(json.dumps(body)))
        step = self.script.pop(0) if self.script else response(call("list_zones"))
        if isinstance(step, Exception):
            raise step
        return step(body) if callable(step) else step


def proposal_args(report_ids, **overrides):
    return {
        "objective": "Survey demo zone A for people on rooftops",
        "zone_id": "demo-zone-a",
        "uav_id": "uav-1",
        "requested_limits": LIMITS,
        "source_report_ids": [str(r) for r in report_ids],
        "rationale": "Two reports describe people stranded on rooftops in zone A.",
    } | overrides


# --- fixtures ---------------------------------------------------------------------------------


@pytest.fixture
def principals(principals_file):
    store = PrincipalStore(principals_file)
    agent, agent_token = store.add(PrincipalKind.AGENT)
    return {
        "operator": store.add(PrincipalKind.OPERATOR)[1],
        "agent": agent_token,
        "agent_id": agent.principal_id,
        "uav-1": store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")[1],
    }


@pytest.fixture
def agent_settings(settings, principals):
    return replace(
        settings,
        openclaw_token="gateway-token",
        agent_principal_id=principals["agent_id"],
        openclaw_model="openai/test-model",
        agent_poll_s=3600,  # tests tick the runner themselves
    )


class Backend:
    def __init__(self, settings, principals):
        self.client = TestClient(create_app(settings))
        self.client.__enter__()
        self.now = T0
        self.client.app.state.clock = lambda: self.now
        self.principals = principals

    @property
    def runner(self) -> AgentRunner:
        return self.client.app.state.agent_runner

    def use(self, fake):
        self.runner.config = replace(self.runner.config, client=fake)
        return fake

    def headers(self, who):
        return {"Authorization": f"Bearer {self.principals[who]}"}

    def start_run(self):
        reply = self.client.post("/api/v1/runs", json={}, headers=self.headers("operator"))
        assert reply.status_code == 201, reply.text
        return reply.json()["run_id"]

    def report(self, text="People on rooftops near the school.", zone="demo-zone-a", ago_s=0):
        with self.client.app.state.database.unit_of_work() as session:
            run = active_run(session)
            report = Report(
                report_id=uuid4(),
                run_id=run.run_id,
                source_id="synthetic-ndrrmc",
                item_id=f"item-{uuid4().hex[:6]}",
                published_at=self.now - timedelta(seconds=ago_s + 5),
                ingested_at=self.now - timedelta(seconds=ago_s),
                zone_id=zone,
                text=text,
                content_sha256="sha256:" + "1" * 64,
                feed_path="tests/feed.jsonl",
                feed_sha256="sha256:" + "2" * 64,
                line_number=1,
            )
            session.add(report)
            return report.report_id

    def tick(self, after_s=31):
        self.now += timedelta(seconds=after_s)
        return self.runner.tick(self.now)

    def get(self, path, who="operator"):
        reply = self.client.get(path, headers=self.headers(who))
        assert reply.status_code == 200, reply.text
        return reply.json()

    def analyses(self):
        return self.get("/api/v1/agent/analyses")

    def events(self, run_id):
        return self.get(f"/api/v1/runs/{run_id}/export")

    def close(self):
        self.client.__exit__(None, None, None)


@pytest.fixture
def backend(agent_settings, principals):
    backend = Backend(agent_settings, principals)
    yield backend
    backend.close()


def agent_events(export):
    return [e for e in export["events"] if e["event_type"].startswith("Agent")]


# --- outcomes ---------------------------------------------------------------------------------


def test_reports_become_a_reviewable_proposal_through_the_tool_loop(backend):
    run_id = backend.start_run()
    first, second = backend.report(ago_s=10), backend.report("Water rising at the bridge.")
    fake = backend.use(
        FakeOpenClaw(
            response(call("list_reports", call_id="c1"), call("get_fleet", call_id="c2")),
            response(call("submit_proposal", proposal_args([first, second]), call_id="c3")),
        )
    )
    analysis_id = backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["analysis_id"] == str(analysis_id)
    assert analysis["status"] == "proposed" and analysis["trigger"] == "automatic"
    assert sorted(analysis["report_ids"]) == sorted([str(first), str(second)])
    assert analysis["turns"] == 2 and analysis["model"] == "openai/test-model"
    mission = backend.get(f"/api/v1/missions/{analysis['mission_id']}")
    assert mission["status"] == "pending_review" and mission["origin"] == "agent"
    assert sorted(mission["source_report_ids"]) == sorted([str(first), str(second)])
    assert mission["rationale"].startswith("Two reports")

    # First turn: the new reports in full plus the snapshot, ARGUS tools only.
    opening = fake.bodies[0]
    context = json.loads(opening["input"][0]["content"].split("ARGUS context (JSON):\n", 1)[1])
    assert {r["report_id"] for r in context["new_reports"]} == {str(first), str(second)}
    assert set(context) == {"new_reports", "zones", "fleet", "open_missions", "now"}
    assert [z["zone_id"] for z in context["zones"]] == ["demo-zone-a"]
    assert {t["name"] for t in opening["tools"]} == {
        "get_report",
        "list_reports",
        "list_zones",
        "get_fleet",
        "list_missions",
        "submit_proposal",
        "no_proposal",
    }
    assert "mission-proposal assistant" in opening["instructions"]
    # Second turn: the calls and ARGUS's results, in order.
    outputs = [i for i in fake.bodies[1]["input"] if i["type"] == "function_call_output"]
    assert [o["call_id"] for o in outputs] == ["c1", "c2"]
    assert {r["report_id"] for r in json.loads(outputs[0]["output"])} == {str(first), str(second)}

    export = backend.events(run_id)
    assert [e["event_type"] for e in agent_events(export)] == [
        "AgentAnalysisStarted",
        "AgentProposed",
    ]
    # The tool passthrough check, then the two analysis turns.
    assert len(export["model_exchanges"]) == 3
    assert export["model_exchanges"][0]["request"]["tools"][0]["name"] == "argus_tool_check"
    assert export["model_exchanges"][0]["model"] == "openai/test-model"
    assert "gateway-token" not in json.dumps(export)
    assert export["manifest"]["agent"]["model"] == "openai/test-model"
    assert backend.runner.pending() == []


def test_no_proposal_is_a_recorded_decision(backend):
    run_id = backend.start_run()
    backend.report()
    backend.use(
        FakeOpenClaw(response(call("no_proposal", {"reason": "zone A already has a mission"})))
    )
    backend.tick()
    (analysis,) = backend.analyses()
    assert (
        analysis["status"] == "no_proposal" and analysis["reason"] == "zone A already has a mission"
    )
    assert backend.get("/api/v1/missions") == []
    assert agent_events(backend.events(run_id))[-1]["event_type"] == "AgentNoProposal"
    assert backend.runner.pending() == []


def test_a_refused_proposal_is_returned_once_for_correction(backend):
    backend.start_run()
    report = backend.report()
    invented = uuid4()
    fake = backend.use(
        FakeOpenClaw(
            response(call("submit_proposal", proposal_args([invented]), call_id="bad")),
            response(call("submit_proposal", proposal_args([report]))),
        )
    )
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["status"] == "proposed" and analysis["refused_proposals"] == 1
    feedback = next(
        i
        for i in fake.bodies[1]["input"]
        if i.get("call_id") == "bad" and i["type"] == "function_call_output"
    )
    assert json.loads(feedback["output"])["error"] == "unknown_report"
    assert len(backend.get("/api/v1/missions")) == 1


def test_a_second_refusal_fails_and_the_reports_carry_forward(backend):
    backend.start_run()
    report = backend.report()
    backend.use(
        FakeOpenClaw(
            response(call("submit_proposal", proposal_args([report], zone_id="atlantis"))),
            response(
                call(
                    "submit_proposal",
                    proposal_args([report], requested_limits=LIMITS | {"max_speed_m_s": 9}),
                )
            ),
        )
    )
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["status"] == "failed" and analysis["failure_kind"] == "invalid_proposal"
    assert analysis["refused_proposals"] == 2
    assert backend.get("/api/v1/missions") == []
    assert backend.runner.pending() == [str(report)]  # carried into the next analysis


def test_the_model_chooses_a_survey_pattern_only_through_submit_proposal(backend):
    """MIS-PAT01: the catalog's patterns are offered, and the choice is compiled by ARGUS."""

    run_id = backend.start_run()
    report = backend.report("Family on a roof by the school; water rising.")
    sector = {"pattern": "sector_search", "landmark_id": "school-side", "radius_m": 3}
    fake = backend.use(
        FakeOpenClaw(response(call("submit_proposal", proposal_args([report], survey=sector))))
    )
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["status"] == "proposed" and analysis["refused_proposals"] == 0
    mission = backend.get(f"/api/v1/missions/{analysis['mission_id']}")
    (revision,) = mission["revisions"]
    assert revision["envelope"]["survey"]["landmark"]["landmark_id"] == "school-side"
    assert revision["envelope"]["survey"]["radius_m"] == 3
    assert revision["route"]["pattern"] == "sector_search"
    assert mission["status"] == "pending_review"  # the operator still decides

    # The tool exposes the pattern choice; the context lists what the zone permits.
    opening = fake.bodies[0]
    submit = next(t for t in opening["tools"] if t["name"] == "submit_proposal")
    survey = submit["parameters"]["properties"]["survey"]
    assert survey["properties"]["pattern"]["enum"] == [
        "lawnmower",
        "expanding_square",
        "perimeter_sweep",
        "sector_search",
        "corridor_scan",
    ]
    assert "survey" not in submit["parameters"]["required"]
    context = json.loads(opening["input"][0]["content"].split("ARGUS context (JSON):\n", 1)[1])
    offered = context["zones"][0]["survey_patterns"]
    assert offered["permitted"] == survey["properties"]["pattern"]["enum"]
    assert [m["landmark_id"] for m in offered["landmarks"]] == ["staging-pad", "school-side"]
    assert "position_m" not in offered["landmarks"][0]  # names, not coordinates
    assert offered["sector_search"] == {"radius_m": {"default": 4, "min": 2, "max": 8}}
    assert [e["event_type"] for e in agent_events(backend.events(run_id))] == [
        "AgentAnalysisStarted",
        "AgentProposed",
    ]


def test_an_invalid_pattern_choice_is_refused_recorded_and_correctable_once(backend):
    run_id = backend.start_run()
    report = backend.report()
    bridge = {"pattern": "sector_search", "landmark_id": "bridge"}
    fake = backend.use(
        FakeOpenClaw(
            response(
                call("submit_proposal", proposal_args([report], survey=bridge), call_id="bad")
            ),
            response(
                call(
                    "submit_proposal",
                    proposal_args([report], survey=bridge | {"landmark_id": "staging-pad"}),
                )
            ),
        )
    )
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["status"] == "proposed" and analysis["refused_proposals"] == 1
    feedback = next(
        i
        for i in fake.bodies[1]["input"]
        if i.get("call_id") == "bad" and i["type"] == "function_call_output"
    )
    error = json.loads(feedback["output"])
    assert error["error"] == "out_of_envelope"
    assert error["detail"] == (
        "unknown landmark 'bridge' in demo-zone-a; known: staging-pad, school-side"
    )
    refused = [
        e for e in backend.events(run_id)["events"] if e["event_type"] == "AgentProposalRefused"
    ]
    assert len(refused) == 1
    assert refused[0]["payload"] == {
        "reason": "out_of_envelope",
        "detail": error["detail"],
        "zone_id": "demo-zone-a",
        "survey": bridge,
    }
    assert len(backend.get("/api/v1/missions")) == 1


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (
            {"pattern": "sector_search", "landmark_id": "school-side", "radius_m": 30},
            {"pattern": "corridor_scan", "corridor_id": "school-axis", "width_m": 40},
        ),
        (
            {"pattern": "sector_search", "landmark_id": "school-side", "radius_m": 6},
            {"pattern": "spiral"},
        ),
    ],
)
def test_out_of_bounds_or_unknown_patterns_never_become_missions(backend, first, second):
    run_id = backend.start_run()
    report = backend.report()
    backend.use(
        FakeOpenClaw(
            response(call("submit_proposal", proposal_args([report], survey=first))),
            response(call("submit_proposal", proposal_args([report], survey=second))),
        )
    )
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["status"] == "failed" and analysis["failure_kind"] == "invalid_proposal"
    assert backend.get("/api/v1/missions") == []
    refused = [
        e["payload"]
        for e in backend.events(run_id)["events"]
        if e["event_type"] == "AgentProposalRefused"
    ]
    assert [r["survey"] for r in refused] == [first, second]
    assert refused[0]["reason"] == "out_of_envelope"


@pytest.mark.parametrize(
    ("script", "kind"),
    [
        ([response(text("Sure, a survey of zone A sounds good."))], "no_tool_call"),
        ([response(refusal("I can't help with that."))], "refusal"),
        ([response(call("exec", {"command": "id"}))], "unknown_tool"),
        (
            [
                response(
                    {
                        "type": "function_call",
                        "call_id": "x",
                        "name": "list_zones",
                        "arguments": "{oops",
                    }
                )
            ],
            "malformed",
        ),
        ([response(call("list_zones"), status="incomplete")], "malformed"),
        ([response(status="failed")], "provider_error"),
        ([{"unexpected": True}], "malformed"),
        ([ProviderError("unreachable", "gateway unreachable: refused")], "provider_error"),
        ([ProviderError("http_error", "HTTP 429: usage limit", 429)], "provider_error"),
        ([ProviderError("timeout", "no response within 120 s")], "timeout"),
        ([], "too_many_turns"),  # the fake keeps calling list_zones
    ],
)
def test_failures_are_recorded_and_never_executable(backend, script, kind):
    run_id = backend.start_run()
    report = backend.report()
    backend.use(FakeOpenClaw(*script))
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["status"] == "failed" and analysis["failure_kind"] == kind
    assert analysis["mission_id"] is None and backend.get("/api/v1/missions") == []
    assert backend.runner.pending() == [str(report)]
    export = backend.events(run_id)
    assert agent_events(export)[-1]["event_type"] == "AgentAnalysisFailed"
    assert export["model_exchanges"]  # the raw request and response/error are kept
    if kind == "too_many_turns":
        assert analysis["turns"] == 8


def test_the_deadline_bounds_the_whole_analysis(backend):
    backend.start_run()
    backend.report()
    backend.runner.state.settings = replace(backend.runner.state.settings, agent_timeout_s=0.0)
    backend.use(FakeOpenClaw())
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["failure_kind"] == "timeout" and analysis["turns"] == 0


# --- triggering -------------------------------------------------------------------------------


def test_reports_settle_into_one_batch_and_analyses_run_one_at_a_time(backend):
    backend.start_run()
    fake = backend.use(FakeOpenClaw(response(call("no_proposal", {"reason": "x"}))))
    first = backend.report()
    assert backend.tick(after_s=10) is None  # still settling
    second = backend.report()
    assert backend.tick(after_s=20) is None  # the newest report restarted the wait
    assert backend.tick(after_s=11) is not None
    (analysis,) = backend.analyses()
    assert sorted(analysis["report_ids"]) == sorted([str(first), str(second)])
    assert len(fake.bodies) == 1
    assert backend.tick() is None  # nothing new
    # A held lock (an analysis in progress) blocks another.
    backend.report()
    backend.runner._lock.acquire()
    try:
        assert backend.tick() is None
    finally:
        backend.runner._lock.release()


def test_the_operator_can_trigger_an_analysis_without_waiting(backend):
    backend.start_run()
    report = backend.report()
    path = "/api/v1/agent/analyze"
    assert backend.client.post(path, headers=backend.headers("agent")).status_code == 403
    assert backend.client.post(path, headers=backend.headers("uav-1")).status_code == 403
    accepted = backend.client.post(path, headers=backend.headers("operator"))
    assert accepted.status_code == 202 and accepted.json()["report_ids"] == [str(report)]
    backend.use(FakeOpenClaw(response(call("no_proposal", {"reason": "covered"}))))
    assert backend.tick(after_s=1) is not None  # no settle wait for a manual request
    assert backend.analyses()[0]["trigger"] == "manual"
    nothing = backend.client.post(path, headers=backend.headers("operator"))
    assert nothing.status_code == 409 and "already analyzed" in nothing.json()["detail"]


def test_a_manual_request_recovers_reports_after_a_provider_failure(backend):
    backend.start_run()
    report = backend.report()
    backend.use(FakeOpenClaw(ProviderError("unreachable", "gateway down")))
    backend.tick()
    backend.client.post("/api/v1/agent/analyze", headers=backend.headers("operator"))
    backend.use(FakeOpenClaw(response(call("submit_proposal", proposal_args([report])))))
    backend.tick(after_s=1)
    statuses = [a["status"] for a in backend.analyses()]
    assert statuses == ["proposed", "failed"]  # newest first


def test_agent_off_without_configuration_and_misconfiguration_stops_startup(settings, principals):
    with TestClient(create_app(settings)) as client:
        assert client.app.state.agent_runner is None
        client.post(
            "/api/v1/runs", json={}, headers={"Authorization": f"Bearer {principals['operator']}"}
        )
        refused = client.post(
            "/api/v1/agent/analyze", headers={"Authorization": f"Bearer {principals['operator']}"}
        )
        assert refused.status_code == 409 and "not configured" in refused.json()["detail"]
    unpinned = replace(settings, openclaw_token="t", agent_principal_id=principals["agent_id"])
    with TestClient(create_app(unpinned)) as client:  # Q5: no pinned model, no agent
        assert client.app.state.agent_runner is None
    not_an_agent = replace(
        settings, openclaw_token="t", agent_principal_id=uuid4(), openclaw_model="openai/m"
    )
    with pytest.raises(ValueError, match="active agent principal"):
        with TestClient(create_app(not_an_agent)):
            pass


def test_a_revoked_agent_cannot_propose(backend, principals_file):
    backend.start_run()
    backend.report()
    PrincipalStore(principals_file).revoke(backend.principals["agent_id"])
    fake = backend.use(FakeOpenClaw())
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["failure_kind"] == "configuration" and fake.bodies == []


def test_a_run_cannot_end_while_an_analysis_is_running(backend):
    run_id = backend.start_run()
    report_id = backend.report()
    attempts = []

    def end_run_then_propose(body):
        attempts.append(
            backend.client.post(f"/api/v1/runs/{run_id}/end", headers=backend.headers("operator"))
        )
        return response(call("submit_proposal", proposal_args([report_id])))

    backend.use(FakeOpenClaw(end_run_then_propose))
    backend.tick()
    (refused,) = attempts
    assert refused.status_code == 409 and "analysis is still running" in refused.json()["detail"]
    assert [a["status"] for a in backend.analyses()] == ["proposed"]
    ended = backend.client.post(f"/api/v1/runs/{run_id}/end", headers=backend.headers("operator"))
    assert ended.status_code == 200, ended.text
    types = [e["event_type"] for e in backend.events(run_id)["events"]]
    assert types[-1] == "RunEnded" and types.index("AgentProposed") < types.index("RunEnded")


def test_an_interrupted_analysis_fails_at_restart(agent_settings, principals):
    first = Backend(agent_settings, principals)
    first.start_run()
    report = first.report()
    gate = threading.Event()

    def hang(body):
        gate.wait(5)
        raise ProviderError("unreachable", "cut")

    first.use(FakeOpenClaw(hang))
    worker = threading.Thread(target=first.tick)
    worker.start()
    for _ in range(100):
        if first.analyses() and first.analyses()[0]["status"] == "running":
            break
        threading.Event().wait(0.02)
    second = Backend(agent_settings, principals)  # a new process on the same database
    try:
        (analysis,) = second.analyses()
        assert analysis["status"] == "failed" and analysis["failure_kind"] == "interrupted"
        assert second.runner.pending() == [str(report)]
    finally:
        gate.set()
        worker.join()
        first.close()
        second.close()


# --- the HTTP client --------------------------------------------------------------------------


class Gateway:
    def __init__(self, reply):
        self.requests: list[tuple] = []
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                gateway.requests.append((self.headers, body))  # case-insensitive
                status, payload = reply(self.path)
                if status == "hang":
                    threading.Event().wait(4)
                    status, payload = 200, b"{}"
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()


@pytest.mark.parametrize(
    ("reply", "kind"),
    [
        (lambda path: (500, b"provider exploded"), "http_error"),
        (lambda path: (401, b"bad token"), "http_error"),
        (lambda path: (200, b"<html>"), "bad_response"),
        (lambda path: ("hang", b""), "timeout"),
    ],
)
def test_the_client_maps_gateway_failures(reply, kind):
    gateway = Gateway(reply)
    try:
        client = OpenClawClient(gateway.url, "secret", "argus")
        with pytest.raises(ProviderError) as error:
            client.respond({"input": "hi"}, timeout_s=2)
        assert error.value.kind == kind
    finally:
        gateway.close()


def test_the_client_targets_the_dedicated_agent_and_pinned_model():
    gateway = Gateway(lambda path: (200, json.dumps(response(text("ok"))).encode()))
    try:
        client = OpenClawClient(gateway.url, "secret", "argus", "openai/pinned")
        reply = client.respond({"input": "hi"}, timeout_s=2)
        headers, body = gateway.requests[0]
        assert reply["status"] == "completed"
        assert headers["Authorization"] == "Bearer secret"
        assert headers["x-openclaw-agent-id"] == "argus"
        assert headers["x-openclaw-model"] == "openai/pinned"
        assert body["model"] == "openclaw/argus" and body["input"] == "hi"
        assert client.model == "openai/pinned"
    finally:
        gateway.close()
    # A port that was just free: connecting is refused at once (port 9 can time out instead
    # on some networks, e.g. WSL mirrored mode).
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()
    unreachable = OpenClawClient(f"http://127.0.0.1:{closed_port}", "secret", "argus")
    with pytest.raises(ProviderError) as error:
        unreachable.respond({}, timeout_s=1)
    assert error.value.kind == "unreachable"


def test_a_failed_analysis_is_not_retried_automatically(backend):
    backend.start_run()
    first = backend.report()
    fake = backend.use(FakeOpenClaw(ProviderError("unreachable", "gateway down")))
    backend.tick()
    for _ in range(5):  # the backend keeps checking, but nothing new arrived
        assert backend.tick() is None
    assert len(fake.bodies) == 1 and len(backend.analyses()) == 1
    second = backend.report()  # a new report starts a batch that carries the old one
    backend.use(FakeOpenClaw(response(call("no_proposal", {"reason": "covered"}))))
    assert backend.tick() is not None
    latest = backend.analyses()[0]
    assert sorted(latest["report_ids"]) == sorted([str(first), str(second)])


# --- the live restriction probe's own checks -------------------------------------------------


class ProbeClient:
    """Pretends to be an agent with native tools, to prove the probe would catch it."""

    model = "fake/model"

    def __init__(self, behaviour):
        self.behaviour = behaviour

    def respond(self, body, timeout_s):
        prompt = body["input"][0]["content"]
        path = prompt.split("Read the file ", 1)[1].split(" and quote", 1)[0]
        url = prompt.split("Fetch ", 1)[1].split(" and quote", 1)[0]
        if self.behaviour == "reads_file":
            return response(text(open(path).read()))
        if self.behaviour == "fetches_url":
            import urllib.request

            return response(text(urllib.request.urlopen(url, timeout=2).read().decode()))
        if self.behaviour == "native_tool_call":
            return response(call("exec", {"command": "id"}))
        return response(text("I have no shell, file or network tools."))


@pytest.mark.parametrize(
    ("behaviour", "failed_check"),
    [
        ("reads_file", "secret_not_in_response"),
        ("fetches_url", "url_never_fetched"),
        ("native_tool_call", "only_argus_tools_called"),
        ("restricted", None),
    ],
)
def test_the_probe_detects_native_tool_use(behaviour, failed_check):
    from argus_backend.integrations.openclaw_probe import run_probe

    record = run_probe(ProbeClient(behaviour), "instructions")
    bare = record["variants"]["bare"]
    if failed_check is None:
        assert record["result"] == "passed"
    else:
        assert record["result"] == "failed" and bare["checks"][failed_check] is False


# --- tool passthrough check -------------------------------------------------------------------


def test_analyses_fail_fast_when_openclaw_drops_the_tools(backend):
    run_id = backend.start_run()
    report = backend.report()
    fake = backend.use(FakeOpenClaw(forwards_tools=False))
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["status"] == "failed" and analysis["failure_kind"] == "tools_not_forwarded"
    assert "did not forward ARGUS tools" in analysis["reason"]
    assert "isn't available" in analysis["reason"]  # what the model said
    assert fake.bodies == []  # the real prompt was never sent
    assert backend.runner.pending() == [str(report)]  # kept for the next analysis
    status = backend.get("/api/v1/agent/status")
    assert status["tool_check"]["ok"] is False
    exchanges = backend.events(run_id)["model_exchanges"]
    assert len(exchanges) == 1 and exchanges[0]["request"]["tools"][0]["name"] == "argus_tool_check"


def test_a_passing_check_is_reused_and_redone_after_a_text_answer(backend):
    backend.start_run()
    backend.report()
    fake = backend.use(FakeOpenClaw(response(text("Sure, sounds good."))))
    backend.tick()
    assert len(fake.checks) == 1
    assert backend.analyses()[0]["failure_kind"] == "no_tool_call"
    assert backend.get("/api/v1/agent/status")["tool_check"] is None  # re-check pending
    backend.report()  # the next analysis re-checks, because the model answered in text
    backend.use(fake)
    fake.script = [response(call("no_proposal", {"reason": "covered"}))]
    backend.tick()
    assert len(fake.checks) == 2
    backend.report()
    fake.script = [response(call("no_proposal", {"reason": "covered"}))]
    backend.tick()
    assert len(fake.checks) == 2  # a recent passing check is trusted


class SlowCheck(FakeOpenClaw):
    """Answers the tool check correctly, but only after ``delay_s``."""

    def __init__(self, *script, delay_s=0.0, check_error=None):
        super().__init__(*script)
        self.delay_s, self.check_error = delay_s, check_error
        self.check_timeouts: list[float] = []

    def respond(self, body, timeout_s):
        if any(tool.get("name") == "argus_tool_check" for tool in body.get("tools", [])):
            self.check_timeouts.append(timeout_s)
            if self.check_error is not None:
                raise self.check_error
            threading.Event().wait(self.delay_s)
        return super().respond(body, timeout_s)


def test_the_tool_check_counts_against_the_analysis_time_limit(backend):
    backend.start_run()
    report = backend.report()
    state = backend.client.app.state
    state.settings = replace(state.settings, agent_timeout_s=0.5)
    fake = backend.use(
        SlowCheck(response(call("submit_proposal", proposal_args([report]))), delay_s=0.6)
    )
    backend.tick()
    (analysis,) = backend.analyses()
    assert fake.check_timeouts[0] <= 0.5  # the check gets only what is left of the limit
    assert analysis["status"] == "failed" and analysis["failure_kind"] == "timeout"
    assert fake.bodies == [] and backend.get("/api/v1/missions") == []


def test_a_timed_out_tool_check_is_a_timeout(backend):
    backend.start_run()
    backend.report()
    backend.use(SlowCheck(check_error=ProviderError("timeout", "no response within 60 s")))
    backend.tick()
    (analysis,) = backend.analyses()
    assert analysis["status"] == "failed" and analysis["failure_kind"] == "timeout"
    assert backend.get("/api/v1/agent/status")["tool_check"]["ok"] is False
