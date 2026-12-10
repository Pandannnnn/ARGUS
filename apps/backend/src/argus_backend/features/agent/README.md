# Agent

Status: implemented for OpenClaw proposals (M1-AGT01).

New accepted reports are analyzed by OpenClaw:
- **Automatic:** after reports have been quiet for `ARGUS_AGENT_SETTLE_S` (default 30 s).
- **Manual:** the operator calls `POST /api/v1/agent/analyze`.

One analysis runs at a time. The backend drives the tool loop: the model can only read ARGUS context and answer with `submit_proposal` or `no_proposal`. A proposal goes through the normal Missions validation and waits for operator review. It never dispatches.

`submit_proposal` may choose a survey pattern from the zone's catalog (`survey`, MIS-PAT01); Missions resolves it and compiles the waypoints. Every refused proposal is returned to the model and recorded as an `AgentProposalRefused` run event.

| File | Responsibility |
|---|---|
| `analysis.py` | `AgentRunner`: batching, single flight, the bounded tool loop, outcomes, restart recovery |
| `tools.py` | The tool schemas and their execution with the agent principal's scopes |
| `models.py` | `agent_analyses` |
| `api.py` | `POST /agent/analyze` (operator), `GET /agent/analyses` (`context:read`) |

The OpenClaw HTTP client is in `integrations/openclaw.py`, and the live restriction probe is in `integrations/openclaw_probe.py`. Setup is in [config/openclaw](../../../../../../config/openclaw/README.md).
