"""Small read endpoints the operator console needs (M1-UI01)."""

from dataclasses import replace

import pytest
from argus_backend.app import create_app
from argus_backend.infrastructure.auth import PrincipalStore
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient

LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}


@pytest.fixture
def keys(principals_file):
    store = PrincipalStore(principals_file)
    agent, agent_key = store.add(PrincipalKind.AGENT)
    return {
        "operator": store.add(PrincipalKind.OPERATOR)[1],
        "agent": agent_key,
        "agent_id": agent.principal_id,
        "uav-1": store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")[1],
    }


def get(client, path, key):
    reply = client.get(path, headers={"Authorization": f"Bearer {key}"})
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_zone_catalog_runs_and_mission_run_filter(settings, keys):
    operator = {"Authorization": f"Bearer {keys['operator']}"}
    with TestClient(create_app(settings)) as client:
        (zone,) = get(client, "/api/v1/zones", keys["agent"])
        assert zone["zone_id"] == "demo-zone-a" and zone["uav_ids"] == ["uav-1"]
        assert zone["caps"]["max_speed_m_s"] == 3 and zone["route_cruise_speed_m_s"] == 2
        assert zone["scenario_verified"] is True and len(zone["polygon_m"]) == 4
        assert (
            client.get(
                "/api/v1/zones", headers={"Authorization": f"Bearer {keys['uav-1']}"}
            ).status_code
            == 403
        )

        first = client.post("/api/v1/runs", json={"label": "one"}, headers=operator).json()
        manual = {
            "objective": "Survey A",
            "zone_id": "demo-zone-a",
            "uav_ids": ["uav-1"],
            "task_classes": ["zone_survey"],
            "limits": LIMITS,
        }
        one = client.post("/api/v1/missions/manual", json=manual, headers=operator).json()
        client.post(f"/api/v1/runs/{first['run_id']}/end", headers=operator)
        second = client.post("/api/v1/runs", json={"label": "two"}, headers=operator).json()
        two = client.post("/api/v1/missions/manual", json=manual, headers=operator).json()

        runs = get(client, "/api/v1/runs", keys["agent"])
        assert [r["label"] for r in runs] == ["two", "one"]
        assert [r["status"] for r in runs] == ["active", "ended"]
        everything = get(client, "/api/v1/missions", keys["operator"])
        assert {m["mission_id"] for m in everything} == {one["mission_id"], two["mission_id"]}
        only_first = get(client, f"/api/v1/missions?run_id={first['run_id']}", keys["operator"])
        assert [m["mission_id"] for m in only_first] == [one["mission_id"]]
        assert only_first[0]["run_id"] == first["run_id"]
        assert second["run_id"] != first["run_id"]


def test_agent_status(settings, keys):
    with TestClient(create_app(settings)) as client:
        status = get(client, "/api/v1/agent/status", keys["operator"])
        assert status == {
            "configured": False,
            "busy": False,
            "model": None,
            "openclaw_agent": None,
            "pending_report_ids": [],
            "tool_check": None,
        }
    configured = replace(
        settings,
        openclaw_token="t",
        agent_principal_id=keys["agent_id"],
        openclaw_model="openai/gpt-6-sol",
        agent_poll_s=3600,
    )
    with TestClient(create_app(configured)) as client:
        status = get(client, "/api/v1/agent/status", keys["operator"])
        assert status["configured"] and status["model"] == "openai/gpt-6-sol"
        assert status["openclaw_agent"] == "argus" and status["busy"] is False
