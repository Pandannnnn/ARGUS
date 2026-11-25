#!/usr/bin/env bash
set -euo pipefail
cd /workspace
case "${1:-backend}" in
  setup) exec uv run --frozen --no-sync python docker/bootstrap.py ;;
  backend)
    if [[ ! -f /data/setup.json ]]; then
      echo 'Run docker compose run --rm setup before starting the backend.' >&2
      exit 1
    fi
    export ARGUS_AGENT_PRINCIPAL_ID
    ARGUS_AGENT_PRINCIPAL_ID="$(/opt/argus-venv/bin/python -c 'import json; print(json.load(open("/data/setup.json"))["agent_principal_id"])')"
    exec uv run --frozen --no-sync uvicorn argus_backend.app:create_app --factory \
      --host 0.0.0.0 --port 8000 --reload --reload-dir apps/backend/src --reload-dir packages/contracts/src
    ;;
  dashboard) exec npm --prefix apps/dashboard run dev -- --host 0.0.0.0 --port 5173 --strictPort ;;
  *) exec "$@" ;;
esac
