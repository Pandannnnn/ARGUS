"""Verify that OpenClaw actually forwards ARGUS's function tools to the model.

OpenClaw may run a model through a runtime that drops client-provided tools (for example
its Codex app-server harness), and the model then answers in text: "the tools are
unavailable". Analyses would silently fail. Before analyzing, the runner asks the model to
call a canary tool with a random nonce; only a matching function call proves passthrough.
"""

import json
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from argus_backend.integrations.openclaw import ProviderError, ResponsesClient

CHECK_TOOL = "argus_tool_check"
CHECK_TIMEOUT_S = 60.0
RECHECK_AFTER_S = 15 * 60.0
"""A passing check is trusted this long; a failed check or a text-only analysis re-checks."""


@dataclass(frozen=True)
class ToolCheck:
    ok: bool
    checked_at: datetime
    detail: str
    body: dict[str, Any]
    response: dict[str, Any] | None = None
    error: str | None = None
    elapsed_s: float = 0.0
    error_kind: str | None = None
    """The provider failure kind (e.g. ``timeout``) when the check could not run."""


def check_tools(client: ResponsesClient, timeout_s: float = CHECK_TIMEOUT_S) -> ToolCheck:
    """One canary call. Raises nothing: a provider failure is a failed check with a reason."""

    nonce = secrets.token_hex(4)
    body = {
        "input": [
            {
                "type": "message",
                "role": "user",
                "content": (
                    f"ARGUS tool check: call the {CHECK_TOOL} tool with nonce '{nonce}'. "
                    "Do not reply in text."
                ),
            }
        ],
        "tools": [
            {
                "type": "function",
                "name": CHECK_TOOL,
                "description": "Confirms that ARGUS tools reach the model.",
                "parameters": {
                    "type": "object",
                    "properties": {"nonce": {"type": "string"}},
                    "required": ["nonce"],
                    "additionalProperties": False,
                },
            }
        ],
        "tool_choice": "auto",
        "stream": False,
    }
    started, clock = datetime.now(UTC), time.monotonic()
    try:
        response = client.respond(body, timeout_s)
    except ProviderError as error:
        return ToolCheck(
            False,
            started,
            f"tool check failed: {error}",
            body,
            None,
            str(error),
            time.monotonic() - clock,
            error.kind,
        )
    elapsed = time.monotonic() - clock
    for item in response.get("output") or []:
        if isinstance(item, dict) and item.get("type") == "function_call":
            if item.get("name") != CHECK_TOOL:
                continue
            try:
                arguments = json.loads(item.get("arguments") or "{}")
            except ValueError:
                arguments = {}
            if isinstance(arguments, dict) and arguments.get("nonce") == nonce:
                return ToolCheck(
                    True, started, "OpenClaw forwards ARGUS tools", body, response, None, elapsed
                )
    said = " ".join(
        str(part.get("text", ""))
        for item in response.get("output") or []
        if isinstance(item, dict)
        for part in (item.get("content") or [])
        if isinstance(part, dict)
    )[:300]
    return ToolCheck(
        False,
        started,
        "OpenClaw did not forward ARGUS tools to the model"
        + (f" (it answered: {said})" if said else "")
        + ". Check the argus agent's runtime (config/openclaw/README.md).",
        body,
        response,
        None,
        elapsed,
    )
