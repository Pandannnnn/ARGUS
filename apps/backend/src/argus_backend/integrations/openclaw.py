"""OpenClaw gateway client for the OpenResponses API (``POST /v1/responses``).

ARGUS declares its own function tools and executes the calls itself (client-executed
functions), so the model reaches ARGUS only through those narrow tools. This module only
moves JSON; the agent slice decides which tools exist and what they may do (ADR 0004).
Requests are self-contained (the whole conversation is sent each turn), so every recorded
request explains the response that followed.
"""

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol


class ProviderError(Exception):
    """OpenClaw or its model provider failed; the analysis ends without a proposal."""

    def __init__(self, kind: str, detail: str, status: int | None = None) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail
        self.status = status


class ResponsesClient(Protocol):
    def respond(self, body: dict[str, Any], timeout_s: float) -> dict[str, Any]: ...

    @property
    def model(self) -> str: ...


@dataclass(frozen=True)
class OpenClawClient:
    base_url: str
    token: str
    agent: str
    pinned_model: str | None = None

    @property
    def model(self) -> str:
        """What the run records: the pinned provider model, or the agent's own default."""

        return self.pinned_model or f"openclaw/{self.agent}"

    def respond(self, body: dict[str, Any], timeout_s: float) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "x-openclaw-agent-id": self.agent,
        }
        if self.pinned_model:
            headers["x-openclaw-model"] = self.pinned_model
        request = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/v1/responses",
            data=json.dumps({"model": f"openclaw/{self.agent}", **body}).encode(),
            method="POST",
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=max(0.1, timeout_s)) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            text = error.read().decode(errors="replace")[:2000]
            raise ProviderError("http_error", f"HTTP {error.code}: {text}", error.code) from error
        except TimeoutError as error:
            raise ProviderError("timeout", f"no response within {timeout_s:.0f} s") from error
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError | socket.timeout):
                raise ProviderError("timeout", f"no response within {timeout_s:.0f} s") from error
            raise ProviderError("unreachable", f"gateway unreachable: {error.reason}") from error
        except OSError as error:
            raise ProviderError("unreachable", f"gateway connection failed: {error}") from error
        try:
            parsed = json.loads(raw)
        except ValueError as error:
            raise ProviderError("bad_response", "the gateway returned non-JSON") from error
        if not isinstance(parsed, dict):
            raise ProviderError("bad_response", "the gateway returned a non-object")
        return parsed
