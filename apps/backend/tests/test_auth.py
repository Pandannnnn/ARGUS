"""Operator, agent and executor authority over HTTP with controlled credentials."""

import json
import logging
import os
import stat
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from argus_backend.app import create_app
from argus_backend.cli import main as admin
from argus_backend.infrastructure import auth
from argus_backend.infrastructure.auth import (
    TOKEN_PREFIX,
    Authenticator,
    CurrentPrincipal,
    PrincipalStore,
    require_executor_for,
    require_scope,
)
from argus_backend.infrastructure.settings import (
    DEFAULT_PRINCIPALS_PATH,
    REPOSITORY_ROOT,
    Settings,
)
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
        [
            "git",
            "check-ignore",
            "--no-index",
            str(relative),
            f"{relative}.lock",
            "data/.principals-tmp",
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.stdout.split() == [str(relative), f"{relative}.lock", "data/.principals-tmp"]


def test_concurrent_admin_writes_cannot_undo_a_revocation(principals_file):
    """An add that loaded before a revoke must not save its stale copy over the revocation."""

    agent, agent_token = PrincipalStore(principals_file).add(PrincipalKind.AGENT)
    adder = PrincipalStore(principals_file)  # a second `argus-admin` process
    loaded, resume = threading.Event(), threading.Event()
    real_load = adder.load

    def paused_load():
        records = real_load()
        loaded.set()
        resume.wait(5)
        return records

    adder.load = paused_load
    add = threading.Thread(target=adder.add, args=(PrincipalKind.OPERATOR,))
    add.start()
    assert loaded.wait(5)
    revoke = threading.Thread(
        target=PrincipalStore(principals_file).revoke, args=(agent.principal_id,)
    )
    revoke.start()
    revoke.join(0.3)
    assert revoke.is_alive(), "revoke must wait for the in-progress add"
    resume.set()
    add.join(5)
    revoke.join(5)

    records = PrincipalStore(principals_file).load()
    assert [r.principal.kind for r in records] == [PrincipalKind.AGENT, PrincipalKind.OPERATOR]
    assert Authenticator(PrincipalStore(principals_file)).authenticate(agent_token) is None


def test_concurrent_reloads_never_pair_stale_records_with_a_newer_file(principals_file):
    store = PrincipalStore(principals_file)
    agent, token = store.add(PrincipalKind.AGENT)
    slow_store = PrincipalStore(principals_file)
    authenticator = Authenticator(slow_store)
    loaded, resume = threading.Event(), threading.Event()
    real_load = slow_store.load

    def paused_load():
        records = real_load()  # the pre-revocation records
        if threading.current_thread().name == "slow":
            loaded.set()
            resume.wait(5)
        return records

    slow_store.load = paused_load
    slow = threading.Thread(target=authenticator.authenticate, args=(token,), name="slow")
    slow.start()
    assert loaded.wait(5)
    store.revoke(agent.principal_id)
    fast = threading.Thread(target=authenticator.authenticate, args=(token,), name="fast")
    fast.start()
    fast.join(0.3)
    assert fast.is_alive(), "a second reload must wait for the first"
    resume.set()
    slow.join(5)
    fast.join(5)
    assert authenticator.authenticate(token) is None


def test_store_directory_is_private_and_unsafe_stores_are_refused(tmp_path, monkeypatch):
    previous = os.umask(0)
    try:
        store = PrincipalStore(tmp_path / "keys" / "principals.json")
        store.add(PrincipalKind.OPERATOR)
    finally:
        os.umask(previous)
    assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700

    store.path.chmod(0o620)
    with pytest.raises(PermissionError, match="not group/world-writable"):
        store.load()
    store.path.chmod(0o600)

    monkeypatch.setattr(auth, "_is_private_group", lambda gid: False)
    for mode in (0o770, 0o777, 0o2770):
        store.path.parent.chmod(mode)
        with pytest.raises(PermissionError, match="must not be writable by other users"):
            store.load()
    for mode in (0o700, 0o755, 0o1777):
        store.path.parent.chmod(mode)
        assert len(store.load()) == 1


def test_group_writable_directory_is_accepted_only_for_a_private_group(tmp_path, monkeypatch):
    """Ubuntu/Debian umask 002 checks `data/` out as 0775 under the user's private group."""

    store = PrincipalStore(tmp_path / "principals.json")
    store.add(PrincipalKind.OPERATOR)
    tmp_path.chmod(0o775)
    monkeypatch.setattr(auth, "_is_private_group", lambda gid: True)
    assert len(store.load()) == 1
    store.add(PrincipalKind.AGENT)
    tmp_path.chmod(0o777)  # world-writable is never accepted
    with pytest.raises(PermissionError, match="must not be writable by other users"):
        store.load()


def test_private_group_requires_the_users_own_unshared_group(monkeypatch):
    me = SimpleNamespace(pw_name="pilot", pw_uid=1000, pw_gid=1000)
    other = SimpleNamespace(pw_name="guest", pw_uid=1001, pw_gid=1001)
    groups = {
        1000: SimpleNamespace(gr_name="pilot", gr_mem=[]),
        1001: SimpleNamespace(gr_name="guest", gr_mem=[]),
        100: SimpleNamespace(gr_name="users", gr_mem=["pilot", "guest"]),
        1002: SimpleNamespace(gr_name="pilot", gr_mem=["guest"]),
    }
    users = [me, other]
    monkeypatch.setattr(auth.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(auth.pwd, "getpwuid", lambda uid: {1000: me, 1001: other}[uid])
    monkeypatch.setattr(auth.pwd, "getpwall", lambda: users)
    monkeypatch.setattr(auth.grp, "getgrgid", lambda gid: groups[gid])
    assert auth._is_private_group(1000) is True
    assert auth._is_private_group(1001) is False  # someone else's group
    assert auth._is_private_group(100) is False  # shared group
    assert auth._is_private_group(4242) is False  # unknown group
    groups[1000] = SimpleNamespace(gr_name="pilot", gr_mem=["guest"])
    assert auth._is_private_group(1000) is False  # another member
    groups[1000] = SimpleNamespace(gr_name="pilot", gr_mem=[])
    users.append(SimpleNamespace(pw_name="intruder", pw_uid=1003, pw_gid=1000))
    assert auth._is_private_group(1000) is False  # another user's primary group


def test_unsafe_directory_is_refused_before_a_token_is_issued(tmp_path, monkeypatch, capsys):
    unsafe = tmp_path / "shared"
    unsafe.mkdir()
    unsafe.chmod(0o777)
    principals_file = unsafe / "principals.json"
    monkeypatch.setenv("ARGUS_PRINCIPALS_FILE", str(principals_file))
    assert admin(["principals", "add", "--kind", "operator"]) == 2
    output = capsys.readouterr()
    assert "token" not in output.out and TOKEN_PREFIX not in output.out
    assert output.err.startswith("error: ") and "must not be writable by other users" in output.err
    assert not principals_file.exists()


def test_admin_cli_reports_store_errors_without_a_traceback(monkeypatch, capsys, principals_file):
    monkeypatch.setenv("ARGUS_PRINCIPALS_FILE", str(principals_file))
    principals_file.write_text('{"schema_version": 1, "princ')
    principals_file.chmod(0o600)
    assert admin(["principals", "list"]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    principals_file.chmod(0o660)
    assert admin(["principals", "add", "--kind", "agent"]) == 2
    assert "not group/world-writable" in capsys.readouterr().err


def test_store_path_expands_the_home_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ARGUS_PRINCIPALS_FILE", "~/argus/principals.json")
    assert Settings.from_environment().principals_file == tmp_path / "argus" / "principals.json"


def test_tampered_store_stops_startup(settings, principals_file):
    PrincipalStore(principals_file).add(PrincipalKind.AGENT)
    document = json.loads(principals_file.read_text())
    document["principals"][0]["principal"]["scopes"].append("mission:approve")
    principals_file.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="cannot hold: mission:approve"):
        with TestClient(create_app(settings)):
            pass


def test_relative_store_path_is_anchored_at_the_repository(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ARGUS_PRINCIPALS_FILE", "data/elsewhere.json")
    assert (
        Settings.from_environment().principals_file == REPOSITORY_ROOT / "data" / "elsewhere.json"
    )


def test_oversized_uav_path_is_refused_not_an_error(client, tokens):
    response = client.post(f"/test/executors/{'u' * 600}/claim", headers=bearer(tokens["executor"]))
    assert response.status_code == 403 and response.json()["reason"] == "wrong_principal"


def test_whoami_documents_its_rejection(client):
    responses = client.get("/openapi.json").json()["paths"]["/api/v1/auth/whoami"]["get"][
        "responses"
    ]
    assert responses["401"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/RejectionResult"
    }
