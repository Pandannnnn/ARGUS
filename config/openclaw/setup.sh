#!/usr/bin/env bash
# M1-AGT01: configure OpenClaw for ARGUS in the isolated profile `argus` (~/.openclaw-argus).
#
#   bash config/openclaw/setup.sh [--model openai/<model>] [--rotate-token]
#
# Applies argus.patch.json5 (gateway on 127.0.0.1:18789 with token auth and /v1/responses,
# the locked-down `argus` agent), generates a gateway token once (kept in the profile's
# config, never in Git), optionally pins the agent's model without fallbacks, and saves the
# effective tool policy to data/openclaw/effective-policy.json for evidence.
# Sign-in to the ChatGPT/Codex subscription is interactive and done by the owner:
#   openclaw --profile argus models auth login --provider openai --method oauth --agent argus
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OC=(openclaw --profile argus)
MODEL=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --model) MODEL="$2"; shift 2 ;;
    --rotate-token) ROTATE=1; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

command -v openclaw > /dev/null || { echo "openclaw is not installed" >&2; exit 1; }
echo "[openclaw] $("${OC[@]}" --version)"
mkdir -p "$HOME/.openclaw-argus/workspaces/argus"
"${OC[@]}" config patch --file "$ROOT/config/openclaw/argus.patch.json5"

# `openclaw config get` redacts secrets, so the token is also kept in a private file that
# ARGUS reads through ARGUS_OPENCLAW_TOKEN. `--rotate-token` replaces it.
TOKEN_FILE="$HOME/.openclaw-argus/argus-gateway.token"
if [[ ! -s "$TOKEN_FILE" || "${ROTATE:-0}" == 1 ]]; then
  (umask 077 && python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$TOKEN_FILE")
  # Pass the token over stdin: a random token may begin with '-' and be parsed as
  # a CLI option; credentials also should not appear in a process argument list.
  python3 -c 'import json,sys; print(json.dumps({"gateway":{"auth":{"token":open(sys.argv[1]).read().strip()}}}))' \
    "$TOKEN_FILE" | "${OC[@]}" config patch --stdin > /dev/null
  echo "[openclaw] wrote a new gateway token to $TOKEN_FILE (mode 600, not in Git)"
fi

if [[ -n "$MODEL" ]]; then
  # One pinned model, no fallback (owner decision Q5).
  printf '{agents: {entries: {argus: {model: {primary: "%s", fallbacks: []}}}}}' "$MODEL" \
    | "${OC[@]}" config patch --stdin --replace-path agents.entries.argus.model
  # Pin that model to OpenClaw's built-in runtime too, so no plugin harness can take it over.
  printf '{agents: {entries: {argus: {models: {"%s": {agentRuntime: {id: "openclaw"}}}}}}}' \
    "$MODEL" | "${OC[@]}" config patch --stdin
  echo "[openclaw] pinned argus to $MODEL"
fi

"${OC[@]}" config validate
mkdir -p "$ROOT/data/openclaw"
"${OC[@]}" sandbox explain --agent argus --json > "$ROOT/data/openclaw/effective-policy.json"
echo "[openclaw] effective policy: data/openclaw/effective-policy.json"
cat << 'NEXT'
[openclaw] after starting the gateway, confirm ARGUS tools reach the model:
  ARGUS_OPENCLAW_TOKEN="$(cat ~/.openclaw-argus/argus-gateway.token)" uv run --frozen argus-admin openclaw check-tools
[openclaw] next:
  openclaw --profile argus gateway --port 18789          # run the gateway (foreground)
  export ARGUS_OPENCLAW_TOKEN="$(cat ~/.openclaw-argus/argus-gateway.token)"
NEXT
