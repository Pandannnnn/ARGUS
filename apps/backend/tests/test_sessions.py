"""Operator dashboard sign-in: names, passwords and never-expiring sessions (M1-UI01)."""

import io
import time

import pytest
from argus_backend import cli
from argus_backend.app import create_app
from argus_backend.infrastructure.auth import PrincipalStore
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery"


@pytest.fixture
def store(principals_file):
    return PrincipalStore(principals_file)


@pytest.fixture
def operator(store):
    principal, token = store.add(PrincipalKind.OPERATOR)
    store.set_password("pandan", PASSWORD, principal_id=principal.principal_id)
    return principal, token


@pytest.fixture
def client(settings, operator):
    with TestClient(create_app(settings)) as client:
        yield client


def login(client, username="pandan", password=PASSWORD):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_sign_in_returns_a_session_that_acts_as_the_operator(client, operator):
    principal, _ = operator
    reply = login(client)
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["name"] == "pandan" and body["principal"]["kind"] == "operator"
    assert body["token"].startswith("argus_s_")
    me = client.get("/api/v1/auth/whoami", headers=bearer(body["token"]))
    assert me.json()["principal_id"] == str(principal.principal_id)
    # The session has the operator's authority: it can start a run.
    started = client.post("/api/v1/runs", json={}, headers=bearer(body["token"]))
    assert started.status_code == 201


def test_wrong_credentials_get_one_generic_answer(client):
    for username, password in (("pandan", "wrong password!!"), ("nobody", PASSWORD)):
        start = time.monotonic()
        reply = login(client, username, password)
        assert reply.status_code == 401
        assert reply.json()["detail"] == "wrong username or password"
        assert time.monotonic() - start >= 0.5


def test_sessions_survive_restart_and_end_only_at_sign_out(settings, operator):
    with TestClient(create_app(settings)) as first:
        token = login(first).json()["token"]
    with TestClient(create_app(settings)) as second:  # a backend restart
        assert second.get("/api/v1/auth/whoami", headers=bearer(token)).status_code == 200
        assert second.post("/api/v1/auth/logout", headers=bearer(token)).json() == {
            "signed_out": True
        }
        assert second.get("/api/v1/auth/whoami", headers=bearer(token)).status_code == 401


def test_logout_needs_a_session_not_a_key(client, operator):
    _, key = operator
    reply = client.post("/api/v1/auth/logout", headers=bearer(key))
    assert reply.status_code == 409 and reply.json()["reason"] == "invalid_transition"


def test_revoking_the_operator_ends_their_sessions(client, operator, store):
    principal, _ = operator
    token = login(client).json()["token"]
    store.revoke(principal.principal_id)
    assert client.get("/api/v1/auth/whoami", headers=bearer(token)).status_code == 401
    assert login(client).status_code == 401


def test_only_operators_get_passwords_and_names_are_unique(store, operator):
    agent, _ = store.add(PrincipalKind.AGENT)
    with pytest.raises(ValueError, match="only operators"):
        store.set_password("bot", PASSWORD, principal_id=agent.principal_id)
    second, _ = store.add(PrincipalKind.OPERATOR)
    with pytest.raises(ValueError, match="already used"):
        store.set_password("pandan", PASSWORD, principal_id=second.principal_id)
    with pytest.raises(ValueError, match="at least 12"):
        store.set_password("pandan", "short")
    with pytest.raises(ValueError, match="lowercase"):
        store.set_password("Pandan!", PASSWORD, principal_id=second.principal_id)
    store.set_password("pandan", "a brand new password")  # change by name
    record = next(r for r in store.load() if r.name == "pandan")
    assert PASSWORD not in str(record.to_json()) and record.password["scheme"] == "scrypt"


def test_cli_sets_a_password_from_stdin(store, settings, monkeypatch, capsys):
    principal, _ = store.add(PrincipalKind.OPERATOR)
    monkeypatch.setattr(cli.Settings, "from_environment", classmethod(lambda cls: settings))
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    code = cli.main(
        [
            "principals",
            "set-password",
            "--name",
            "ops",
            "--principal-id",
            str(principal.principal_id),
            "--password-stdin",
        ]
    )
    assert code == 0 and "ops" in capsys.readouterr().out
    assert store.load()[-1].name == "ops"
