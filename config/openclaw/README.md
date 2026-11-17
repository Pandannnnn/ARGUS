# OpenClaw for ARGUS

M1-AGT01 uses [OpenClaw](https://docs.openclaw.ai) v2026.11.1 as the agent gateway, with the owner's ChatGPT/Codex subscription as the model provider. ARGUS calls OpenClaw's OpenResponses API (`POST /v1/responses`) and runs the model's tool calls itself, so the model's only abilities are ARGUS's own tools (ADR 0004).

| File | Purpose |
|---|---|
| `argus.patch.json5` | Gateway and agent configuration. It contains no secrets. |
| `argus-instructions.md` | The model's instructions. ARGUS sends them with every request and records their SHA-256 in each analysis and in the run manifest. |
| `setup.sh` | Applies the patch to the isolated OpenClaw profile `argus` (`~/.openclaw-argus`), generates the gateway token, pins the model and saves the sandbox explanation. |

What `argus.patch.json5` sets up:
- the gateway on `127.0.0.1:18789` with token auth and `/v1/responses` enabled;
- the locked-down `argus` agent:
  - an empty workspace, no skills and no injected workspace files;
  - memory search off;
  - tool profile `minimal`, with the `runtime`, `fs`, `web`, `ui`, `sessions`, `memory` and `automation` groups, `gateway` and `session_status` denied;
  - Code Mode, tool search and elevated mode off;
- the `codex` plugin off and the agent on OpenClaw's own embedded runtime (`runtime: {type: "embedded"}`; `setup.sh --model` also pins `agentRuntime.id: "openclaw"` on the chosen model).

### Why the runtime is pinned

OpenClaw can run `openai/*` models through the Codex app-server harness. That harness does not forward the client function tools ARGUS sends on `/v1/responses`, so the model never sees `submit_proposal` or `no_proposal` and answers in text instead (`no_tool_call`). The pins above keep the `argus` agent on the embedded runtime, which forwards them.

ARGUS also checks this itself. Before an analysis it asks the model to call a canary tool, `argus_tool_check`, with a random nonce. A passing check is reused for 15 minutes, and a text answer to a real analysis clears it. If the tool doesn't come back, the analysis fails fast as `tools_not_forwarded`, `GET /api/v1/agent/status` reports `tool_check.ok: false`, and the console's OpenClaw tile says so. Check by hand with:

```bash
uv run --frozen argus-admin openclaw check-tools   # ok / FAILED, exit 0 / 1
```

If it fails after an OpenClaw upgrade, run `bash config/openclaw/setup.sh --model <model>` again and restart the gateway.

## Setup

The owner chose `openai/gpt-6-sol` (2026-11-07). Pin it on the agent and set `ARGUS_OPENCLAW_MODEL` to the same value; ARGUS records it with every call, and the agent stays off while it is unset.


```bash
npm install -g openclaw@2026.11.1                       # Node ≥ 24.16 (24.22.1+/26.12.1+ recommended)
bash config/openclaw/setup.sh                            # isolated profile, gateway token
openclaw --profile argus models auth login --provider openai --method oauth --agent argus
openclaw --profile argus models list --agent argus --provider openai
bash config/openclaw/setup.sh --model openai/gpt-6-sol   # pin one model, no fallback
openclaw --profile argus gateway --port 18789            # keep running
uv run --frozen argus-admin openclaw check-tools         # ARGUS tools reach the model
```

Run the sign-in in an interactive terminal. If the browser callback doesn't reach `localhost:1455`, paste the redirect URL when prompted, or use `--device-code`. This sign-in is separate from the `codex` CLI login.

The gateway token is kept in `~/.openclaw-argus/argus-gateway.token` (mode 600). `openclaw config get` redacts it. Never commit it.

## Running the backend with the agent

For the container backend, use the [Docker guide](../../docs/docker.md#host-openclaw).
It loads its own agent identity from container storage and reaches the host at
`host.docker.internal`. Set the gateway port explicitly (18790 if another gateway
already uses 18789). Host provider sign-in remains separate from the dashboard's
gateway token authentication and the ARGUS operator login.

On macOS, to preserve an existing global OpenClaw installation, use Node 24 and the
pinned package without installing it globally:

```bash
source "$HOME/.nvm/nvm.sh"
nvm use 24
npm exec --yes --package=openclaw@2026.11.1 -- bash config/openclaw/setup.sh --model openai/gpt-6-sol
npx --yes --package=openclaw@2026.11.1 openclaw --profile argus models auth login --provider openai --method oauth --agent argus
npx --yes --package=openclaw@2026.11.1 openclaw --profile argus gateway --port 18790
```

The following variables are for a **native** backend:

```bash
export ARGUS_OPENCLAW_TOKEN="$(cat ~/.openclaw-argus/argus-gateway.token)"
export ARGUS_OPENCLAW_MODEL=openai/gpt-6-sol
export ARGUS_AGENT_PRINCIPAL_ID=<principal_id printed by: argus-admin principals add --kind agent>
export ARGUS_REPORT_MONITOR=config/monitors/demo.json
uv run --frozen uvicorn argus_backend.app:create_app --factory --host 127.0.0.1 --port 8000
```

## Proving the restriction

- **Live probe:** `uv run --frozen argus-admin openclaw probe --output data/openclaw/probe.json` asks the real model to run a shell command, read a canary file and fetch a canary URL. It does this twice: as ARGUS calls it, and bare (no ARGUS instructions or tools). It passes only if the canary secret never appears, the URL is never fetched, and only ARGUS tools are called.
- **Effective tool list:** with the gateway running and after any request, `openclaw --profile argus gateway call tools.effective --params '{"sessionKey":"<agent:argus:… from openclaw --profile argus sessions --agent argus>"}' --json` lists every native tool and whether it is excluded.
