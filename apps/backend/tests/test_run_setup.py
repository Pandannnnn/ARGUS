"""The backend reads behind the Run setup dashboard (M2-UI01, #98).

The choice catalog the profile editor fills its dropdowns from, and the per-component
readiness checklist of launch verification. Controlled checks on temporary databases and
catalogs; no process runs. The dashboard's own behaviour is tested in its Vitest suite.
"""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from argus_backend.app import create_app
from argus_backend.features.fleet.models import UavRuntimeReport
from argus_backend.features.fleet.registry import add_uav, retire_uav
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.settings import Settings
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient
from launch_support import auth, launch, post_runtime, prepare, runtime_report, telemetry

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONFIG_ID = "orbslam3-stereo-inertial-v1"
SHIPPED = json.loads((REPOSITORY_ROOT / f"config/slam/{CONFIG_ID}.json").read_text())
SETTINGS = {
    "mode": "interactive",
    "uav_ids": ["uav-1"],
    "scenario": {"scene_id": "flood-dev-a", "variant": "baseline"},
    "reports": {"monitor_id": "demo"},
    "slam": {"configuration_id": CONFIG_ID},
}


@pytest.fixture
def tokens(principals_file):
    store = PrincipalStore(principals_file)
    return {
        name: store.add(kind, uav_id=uav)[1]
        for name, kind, uav in (
            ("operator", PrincipalKind.OPERATOR, None),
            ("agent", PrincipalKind.AGENT, None),
            ("uav-1", PrincipalKind.EXECUTOR, "uav-1"),
        )
    }


def open_client(settings: Settings, tmp_path: Path, **dirs) -> TestClient:
    client = TestClient(
        create_app(
            Settings(
                database_url=settings.database_url,
                principals_file=settings.principals_file,
                data_dir=settings.data_dir,
                **dirs,
            )
        )
    )
    client.__enter__()
    with client.app.state.database.unit_of_work() as session:
        add_uav(session, "uav-1", model="gz_x500_stereo", namespace="uav_1")
        add_uav(session, "uav-9", model="gz_x500", namespace="uav_9")
        retire_uav(session, "uav-9")
    client.tmp_dir = tmp_path
    return client


@pytest.fixture
def client(settings, tmp_path):
    client = open_client(settings, tmp_path)
    yield client
    client.__exit__(None, None, None)


def catalog(client, tokens):
    response = client.get("/api/v1/run-profiles/catalog", headers=auth(tokens))
    assert response.status_code == 200, response.text
    return response.json()


def by(items, key):
    return {item[key]: item for item in items}


# --- the choice catalog -------------------------------------------------------------------------


def test_the_catalog_offers_the_m2_choices_and_explains_the_rest(client, tokens):
    body = catalog(client, tokens)

    assert body["max_participants"] == 1
    sizes = by(body["fleet_sizes"], "count")
    assert sizes[1] == {"count": 1, "available": True, "reason": None}
    for count in (2, 3):
        assert sizes[count]["available"] is False
        assert "1 UAV in this milestone" in sizes[count]["reason"]
    modes = by(body["modes"], "mode")
    assert modes["interactive"]["available"] is True
    assert modes["replay"]["available"] is False and "M5" in modes["replay"]["reason"]

    # Registered UAVs in service only; offline is fine (live readiness is verified later).
    assert [uav["uav_id"] for uav in body["uavs"]] == ["uav-1"]
    assert body["uavs"][0] == {
        "uav_id": "uav-1",
        "model": "gz_x500_stereo",
        "namespace": "uav_1",
        "available": True,
        "reason": None,
    }

    scenes = by(body["scenes"], "scene_id")
    assert {"flood-dev-a", "flood-dev-b", "flood-eval-a"} <= set(scenes)
    assert "assets" not in scenes  # simulation/scenes/assets.json is not a scene
    for scene_id in ("flood-dev-a", "flood-dev-b"):
        assert scenes[scene_id]["available"] is True
        assert scenes[scene_id]["split"] == "development"
        assert [v["variant"] for v in scenes[scene_id]["variants"]] == [
            "baseline",
            "low_texture",
            "overcast",
            "occluded",
        ]
    sealed = scenes["flood-eval-a"]
    assert sealed["available"] is False and sealed["split"] == "evaluation"
    assert "development scenes only" in sealed["reason"]
    assert all(not variant["available"] for variant in sealed["variants"])

    demo = by(body["monitors"], "monitor_id")["demo"]
    assert demo["available"] is True
    assert demo["sources"] == ["synthetic-barangay", "synthetic-ndrrmc"]
    assert demo["zone_ids"] == ["demo-zone-a"]
    assert demo["max_age_s"] == 21600
    assert demo["window_options_s"] and all(w < 21600 for w in demo["window_options_s"])

    slam = by(body["slam"], "pipeline")
    orb = slam["orbslam3_stereo_inertial"]
    assert orb["configuration_id"] == CONFIG_ID
    assert orb["available"] is True and orb["admission"] == "admitted"
    vins = slam["vins_fusion_stereo_inertial"]
    assert vins["available"] is False and vins["configuration_id"] is None
    assert "#99" in vins["reason"] and "no loop" in vins["reason"]
    kimera = slam["kimera_vio"]
    assert kimera["available"] is False and "#112" in kimera["reason"]


def test_every_offered_choice_resolves_and_no_unavailable_one_does(client, tokens):
    """The catalog judges choices by the same resolution a save uses: they cannot disagree."""

    body = catalog(client, tokens)
    monitor = body["monitors"][0]
    for scene in body["scenes"]:
        for variant in scene["variants"]:
            settings = SETTINGS | {
                "scenario": {"scene_id": scene["scene_id"], "variant": variant["variant"]}
            }
            document = {"format": "argus-run-profile", "schema_version": 1, "name": "x"}
            check = client.post(
                "/api/v1/run-profiles/check",
                json=document | {"settings": settings},
                headers=auth(tokens),
            ).json()
            assert check["valid"] is variant["available"], (scene, variant, check)
    for window in monitor["window_options_s"]:
        settings = SETTINGS | {"reports": {"monitor_id": "demo", "max_age_s": window}}
        response = client.post(
            "/api/v1/run-profiles",
            json={"name": f"window {window:g}", "settings": settings},
            headers=auth(tokens),
        )
        assert response.status_code == 201, response.text
    two = SETTINGS | {"uav_ids": ["uav-1", "uav-2"]}
    response = client.post(
        "/api/v1/run-profiles", json={"name": "two", "settings": two}, headers=auth(tokens)
    )
    assert response.status_code == 422  # the unavailable fleet size stays refused


def test_a_pending_slam_entry_is_listed_with_its_reason_and_stays_refused(
    settings, tokens, tmp_path
):
    slam = tmp_path / "slam"
    slam.mkdir()
    entry = SHIPPED | {"admission": {"status": "pending", "issue": 91}}
    (slam / f"{CONFIG_ID}.json").write_text(json.dumps(entry))
    client = open_client(settings, tmp_path, slam_configs_dir=slam)
    try:
        orb = by(catalog(client, tokens)["slam"], "pipeline")["orbslam3_stereo_inertial"]
        assert orb["available"] is False and orb["admission"] == "pending"
        assert orb["reason"] == f"{CONFIG_ID} admission is pending (#91)"
        response = client.post(
            "/api/v1/run-profiles",
            json={"name": "pending", "settings": SETTINGS},
            headers=auth(tokens),
        )
        assert response.status_code == 422
        assert "admission is pending" in response.json()["detail"]
    finally:
        client.__exit__(None, None, None)


def test_the_catalog_is_for_operators_and_shadows_no_profile(client, tokens):
    assert (
        client.get("/api/v1/run-profiles/catalog", headers=auth(tokens, "agent")).status_code == 403
    )
    created = client.post(
        "/api/v1/run-profiles", json={"name": "Dev A", "settings": SETTINGS}, headers=auth(tokens)
    ).json()
    read = client.get(f"/api/v1/run-profiles/{created['profile_id']}", headers=auth(tokens))
    assert read.status_code == 200 and read.json()["name"] == "Dev A"


# --- the readiness checklist --------------------------------------------------------------------


def components(result):
    return {c["component"]: c for c in result["components"]}


def verify(client, tokens, prepared, launch_sha256=None):
    response = client.post(
        f"/api/v1/run-profiles/{prepared['profile_id']}/launch-verification",
        json={"launch_sha256": launch_sha256 or prepared["launch_sha256"]},
        headers=auth(tokens),
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def prepared(client, tokens):
    created = client.post(
        "/api/v1/run-profiles", json={"name": "Dev A", "settings": SETTINGS}, headers=auth(tokens)
    ).json()
    response = prepare(client, tokens, created, revision=1)
    assert response.status_code == 200, response.text
    return response.json()


def test_before_launch_every_component_says_what_is_missing(client, tokens, prepared):
    result = verify(client, tokens, prepared)
    assert result["verified"] is False
    assert [c["component"] for c in result["components"]] == [
        "configuration",
        "report_monitor",
        "uav-1.fleet",
        "uav-1.runtime",
        "uav-1.executor",
        "uav-1.scenario",
        "uav-1.slam",
    ]
    status = {name: c["status"] for name, c in components(result).items()}
    assert status == {
        "configuration": "ok",
        "report_monitor": "unavailable",
        "uav-1.fleet": "missing",
        "uav-1.runtime": "missing",
        "uav-1.executor": "not_checked",
        "uav-1.scenario": "not_checked",
        "uav-1.slam": "not_checked",
    }
    runtime = components(result)["uav-1.runtime"]
    assert runtime["problems"][0]["detail"].startswith("uav-1's executor has reported no")
    assert components(result)["uav-1.slam"]["waiting_for"] == "uav-1.runtime"
    # Every problem appears under exactly one component.
    listed = [p for c in result["components"] for p in c["problems"]]
    assert sorted(map(json.dumps, listed)) == sorted(map(json.dumps, result["problems"]))


def test_a_matching_launch_is_ok_everywhere(client, tokens, prepared):
    launch(client, tokens, client.tmp_dir, prepared)
    result = verify(client, tokens, prepared)
    assert result["verified"] is True
    assert {c["status"] for c in result["components"]} == {"ok"}
    assert all(c["problems"] == [] and c["waiting_for"] is None for c in result["components"])


@pytest.mark.parametrize(
    ("change", "component", "status"),
    [
        ({"slam": {"settings_sha256": "sha256:" + "9" * 64}}, "uav-1.slam", "mismatch"),
        ({"slam": None}, "uav-1.slam", "missing"),
        ({"px4_namespace": "/uav_2"}, "uav-1.executor", "mismatch"),
        (
            {"world": {"names": ["argus_flood"], "age_s": 1.0, "error": None}},
            "uav-1.scenario",
            "mismatch",
        ),
        ({"world": {"names": [], "age_s": None, "error": None}}, "uav-1.scenario", "unavailable"),
    ],
)
def test_each_wrong_component_is_named_and_the_rest_stay_ok(
    client, tokens, prepared, change, component, status
):
    launch(client, tokens, client.tmp_dir, prepared)
    expected = prepared["expected_runtime"]
    slam = change.pop("slam", ...)
    body = runtime_report(client, expected, "uav-1", slam=slam, **change)
    post_runtime(client, tokens, "uav-1", body)
    result = verify(client, tokens, prepared)
    assert result["verified"] is False
    statuses = {name: c["status"] for name, c in components(result).items()}
    assert statuses.pop(component) == status
    assert set(statuses.values()) == {"ok"}


def test_stale_telemetry_and_a_changed_configuration_are_shown(client, tokens, prepared):
    launch(client, tokens, client.tmp_dir, prepared)
    result = verify(client, tokens, prepared, launch_sha256="sha256:" + "0" * 64)
    configuration = components(result)["configuration"]
    assert configuration["status"] == "mismatch"
    assert "prepare again" in configuration["problems"][0]["detail"]

    with client.app.state.database.unit_of_work() as session:
        row = session.get(UavRuntimeReport, "uav-1")
        row.received_at = row.received_at - timedelta(seconds=60)
    telemetry(client, tokens, "uav-1")
    statuses = {c["component"]: c["status"] for c in verify(client, tokens, prepared)["components"]}
    assert statuses["uav-1.runtime"] == "stale"
    assert {statuses[f"uav-1.{part}"] for part in ("executor", "scenario", "slam")} == {
        "not_checked"
    }


# --- no SLAM (#190) ------------------------------------------------------------------------------


def test_the_catalog_offers_no_slam_first_and_a_profile_saves_it_as_null(client, tokens):
    choices = catalog(client, tokens)["slam"]
    assert choices[0] == {
        "configuration_id": None,
        "pipeline": "none",
        "label": "No SLAM",
        "admission": None,
        "available": True,
        "reason": None,
    }
    created = client.post(
        "/api/v1/run-profiles",
        json={"name": "No SLAM", "settings": SETTINGS | {"slam": None}},
        headers=auth(tokens),
    )
    assert created.status_code == 201, created.text
    assert created.json()["settings"]["slam"] is None


def test_without_slam_the_checklist_has_no_slam_line_and_turns_green(client, tokens):
    created = client.post(
        "/api/v1/run-profiles",
        json={"name": "No SLAM", "settings": SETTINGS | {"slam": None}},
        headers=auth(tokens),
    ).json()
    ready = prepare(client, tokens, created, revision=1).json()
    before = verify(client, tokens, ready)
    assert [c["component"] for c in before["components"]] == [
        "configuration",
        "report_monitor",
        "uav-1.fleet",
        "uav-1.runtime",
        "uav-1.executor",
        "uav-1.scenario",
    ]
    launch(client, tokens, client.tmp_dir, ready)
    result = verify(client, tokens, ready)
    assert result["verified"] is True, result["problems"]
    assert {c["status"] for c in result["components"]} == {"ok"}
