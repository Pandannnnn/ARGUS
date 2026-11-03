"""Operator, agent and executor authority over HTTP with controlled credentials."""

import json
import logging
import stat
import subprocess
from pathlib import Path
from uuid import UUID

import pytest
from argus_backend.app import create_app
from argus_backend.cli import main as admin
from argus_backend.infrastructure.auth import (
    TOKEN_PREFIX,
    CurrentPrincipal,
    PrincipalStore,
    require_executor_for,
    require_scope,
)
from argus_backend.infrastructure.settings import DEFAULT_PRINCIPALS_PATH, REPOSITORY_ROOT
from argus_contracts import PERMITTED_SCOPES, PrincipalKind, Scope
from fastapi import Depends
from fastapi.testclient import TestClient

KINDS = [
    (PrincipalKind.OPERATOR, None),
    (PrincipalKind.AGENT, None),
    (PrincipalKind.EXECUTOR, "uav-1"),
]


def guarded_app(settings):
    """The real app plus test-only routes guarded by every scope and by UAV binding."""

    app = create_app(settings)
    for scope in Scope:

        def handler(principal=Depends(require_scope(scope))):  # noqa: B008
            return {"principal_id": str(principal.principal_id)}

        app.add_api_route(f"/test/scope/{scope.value}", handler, methods=["POST"])

    @app.post("/test/executors/{uav_id}/claim")
    def claim(uav_id: str, principal: CurrentPrincipal):
        require_executor_for(principal, uav_id)
        return {"uav_id": uav_id}

    return app


@pytest.fixture
def store(principals_file: Path) -> PrincipalStore:
    return PrincipalStore(principals_file)


@pytest.fixture
def tokens(store: PrincipalStore) -> dict[str, str]:
    issued = {}
    for kind, uav_id in KINDS:
        _, issued[kind.value] = store.add(kind, uav_id=uav_id)
    _, issued["executor-uav-2"] = store.add(PrincipalKind.EXECUTOR, uav_id="uav-2")
    return issued


@pytest.fixture
def client(settings, tokens):
    with TestClient(guarded_app(settings)) as test_client:
        yield test_client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("scope", list(Scope), ids=lambda s: s.value)
@pytest.mark.parametrize(("kind", "uav_id"), KINDS, ids=lambda k: getattr(k, "value", k))
def test_permission_matrix(client, tokens, kind, uav_id, scope):
    response = client.post(f"/test/scope/{scope.value}", headers=bearer(tokens[kind.value]))
    if scope in PERMITTED_SCOPES[kind]:
        assert response.status_code == 200
    else:
        assert response.status_code == 403
        assert response.json()["reason"] == "missing_scope"


@pytest.mark.parametrize("kind", ["agent", "executor"])
def test_operator_approval_rejects_agent_and_executor_credentials(client, tokens, kind):
    response = client.post("/test/scope/mission:approve", headers=bearer(tokens[kind]))
    assert response.status_code == 403
    assert response.json() == {
        "schema_version": 1,
        "reason": "missing_scope",
        "detail": f"{kind} principal lacks mission:approve",
    }


def test_operator_approval_accepts_operator(client, tokens):
    response = client.post("/test/scope/mission:approve", headers=bearer(tokens["operator"]))
    assert response.status_code == 200


def test_executor_is_scoped_to_its_uav(client, tokens):
    own = client.post("/test/executors/uav-1/claim", headers=bearer(tokens["executor"]))
    other = client.post("/test/executors/uav-2/claim", headers=bearer(tokens["executor"]))
    operator = client.post("/test/executors/uav-1/claim", headers=bearer(tokens["operator"]))
    assert own.status_code == 200
    assert other.status_code == 403 and other.json()["reason"] == "wrong_principal"
    assert operator.status_code == 403 and operator.json()["reason"] == "wrong_principal"
    second = client.post("/test/executors/uav-2/claim", headers=bearer(tokens["executor-uav-2"]))
    assert second.status_code == 200


def test_forged_actor_fields_grant_nothing(client, tokens):
    forged = {
        **bearer(tokens["agent"]),
        "X-Role": "operator",
        "X-Actor": "human",
        "X-Principal-Kind": "operator",
    }
    body = {"actor": "human", "kind": "operator", "scopes": ["mission:approve"]}
    response = client.post("/test/scope/mission:approve", headers=forged, json=body)
    assert response.status_code == 403
    anonymous = client.post("/test/scope/mission:approve", headers=forged | {"Authorization": ""})
    assert anonymous.status_code == 401


@pytest.mark.parametrize(
    ("authorization", "reason"),
    [
        (None, "malformed"),
        ("", "malformed"),
        ("Basic b3BlcmF0b3I6cGFzc3dvcmQ=", "malformed"),
        ("Bearer", "malformed"),
        (f"Bearer {TOKEN_PREFIX}not-a-real-token", "wrong_principal"),
        ("Bearer operator", "wrong_principal"),
    ],
)
def test_missing_or_invalid_credentials_are_refused(client, authorization, reason):
    headers = {} if authorization is None else {"Authorization": authorization}
    response = client.post("/test/scope/context:read", headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["reason"] == reason


def test_revocation_applies_without_restart(client, store, tokens):
    whoami = client.get("/api/v1/auth/whoami", headers=bearer(tokens["agent"])).json()
    store.revoke(UUID(whoami["principal_id"]))
    response = client.get("/api/v1/auth/whoami", headers=bearer(tokens["agent"]))
    assert response.status_code == 401
    assert client.get("/api/v1/auth/whoami", headers=bearer(tokens["operator"])).status_code == 200


def test_whoami_reports_identity_without_secrets(client, tokens, principals_file):
    response = client.get("/api/v1/auth/whoami", headers=bearer(tokens["executor"]))
    body = response.json()
    assert body["kind"] == "executor" and body["uav_id"] == "uav-1"
    assert set(body["scopes"]) == {"execution:claim", "execution:report"}
    text = response.text
    stored = json.loads(principals_file.read_text())["principals"]
    assert tokens["executor"] not in text
    assert all(record["token_sha256"] not in text for record in stored)


def test_store_holds_only_hashes_with_owner_only_permissions(tokens, principals_file):
    content = principals_file.read_text()
    assert TOKEN_PREFIX not in content
    for token in tokens.values():
        assert token not in content
    assert stat.S_IMODE(principals_file.stat().st_mode) == 0o600


def test_tokens_never_reach_openapi_or_logs(client, tokens, caplog):
    caplog.set_level(logging.DEBUG)
    client.post("/test/scope/mission:approve", headers=bearer(tokens["agent"]))
    client.post("/test/scope/mission:approve", headers=bearer(TOKEN_PREFIX + "forged"))
    document = client.get("/openapi.json")
    for token in tokens.values():
        assert token not in document.text
        assert token not in caplog.text
    schemes = document.json()["components"]["securitySchemes"]
    assert schemes == {
        "ArgusBearer": {
            "type": "http",
            "scheme": "bearer",
            "description": "Per-principal token issued by `argus-admin principals add`.",
        }
    }


def test_store_rejects_kind_scope_escalation(store):
    with pytest.raises(ValueError, match="cannot hold: mission:approve"):
        store.add(PrincipalKind.AGENT, scopes=frozenset({Scope.MISSION_APPROVE}))
    with pytest.raises(ValueError, match="uav_id is required"):
        store.add(PrincipalKind.EXECUTOR)
    assert store.load() == []


def test_admin_cli_issues_lists_and_revokes(monkeypatch, capsys, principals_file, settings):
    monkeypatch.setenv("ARGUS_PRINCIPALS_FILE", str(principals_file))
    assert admin(["principals", "add", "--kind", "executor", "--uav", "uav-1"]) == 0
    issued = dict(
        line.split(":", 1) for line in capsys.readouterr().out.splitlines() if ":" in line
    )
    token = issued["token"].strip()
    principal_id = issued["principal_id"].strip()

    with TestClient(create_app(settings)) as client:
        me = client.get("/api/v1/auth/whoami", headers=bearer(token)).json()
        assert me["principal_id"] == principal_id

        assert admin(["principals", "list"]) == 0
        listed = capsys.readouterr().out
        assert principal_id in listed and "active" in listed and token not in listed

        assert admin(["principals", "revoke", principal_id]) == 0
        capsys.readouterr()
        assert client.get("/api/v1/auth/whoami", headers=bearer(token)).status_code == 401

    assert admin(["principals", "add", "--kind", "executor"]) == 2
    assert "uav_id is required" in capsys.readouterr().err


def test_default_credential_store_is_git_ignored():
    relative = DEFAULT_PRINCIPALS_PATH.relative_to(REPOSITORY_ROOT)
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", str(relative), "data/.principals-tmp"],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.stdout.split() == [str(relative), "data/.principals-tmp"]
