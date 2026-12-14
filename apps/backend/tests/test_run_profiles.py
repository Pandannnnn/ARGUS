"""Run profiles, configured-run snapshots and participant enforcement (M2-CFG01, #96).

Controlled checks on temporary SQLite databases, credential stores and catalogs. The SLAM
catalog here is a test fixture that marks the ORB-SLAM3 configuration admitted; the shipped
``config/slam`` entry is admitted by #91 (M2-SLM01). No process, simulator or model runs.
"""

import hashlib
import importlib.util
import json
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from argus_backend.app import create_app
from argus_backend.features.agent.tools import Toolbox
from argus_backend.features.fleet.registry import add_uav, retire_uav
from argus_backend.features.runs import profiles as profiles_module
from argus_backend.features.runs import resolution
from argus_backend.features.runs.redaction import redact
from argus_backend.features.runs.scenarios import VARIANTS
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.settings import Settings
from argus_contracts import PrincipalKind
from fastapi.testclient import TestClient
from launch_support import launch, prepare
from reports_support import REPORT_ID, seed_report
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONFIG_ID = "orbslam3-stereo-inertial-v1"
PINNED = {
    "pins": "experiments/slam/orbslam3/pins.json",
    "settings_generator": "experiments/slam/orbslam3/argus_orb01/settings.py",
    "rig": "simulation/rigs/stereo-v1.json",
    "calibration": "simulation/models/x500_stereo/calibration.json",
}
SHIPPED = json.loads((REPOSITORY_ROOT / f"config/slam/{CONFIG_ID}.json").read_text())
EARLIER_REPORT = UUID("5f0c1a52-0000-4000-8000-000000000002")
LIMITS = {"min_altitude_m": 3, "max_altitude_m": 6, "max_speed_m_s": 2, "max_duration_sim_s": 300}


def sha256(path: str) -> str:
    return "sha256:" + hashlib.sha256((REPOSITORY_ROOT / path).read_bytes()).hexdigest()


def slam_entry(**overrides):
    return {
        "schema_version": 1,
        "configuration_id": CONFIG_ID,
        "pipeline": "orbslam3_stereo_inertial",
        "version": 1,
        "upstream": {"orbslam3_commit": "4452a3c4ab75b1cde34e5505a36ec3f9edcdc4c4"},
        "files": [{"role": r, "path": p, "sha256": sha256(p)} for r, p in PINNED.items()],
        "runtime": SHIPPED["runtime"],
        # Test fixture: admitted with an existing evidence record.
        "admission": {"status": "admitted", "issue": 91, "evidence": "docs/evidence/m3-orb01.md"},
        **overrides,
    }


def write_slam(directory: Path, entry: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{entry['configuration_id']}.json").write_text(json.dumps(entry))


@pytest.fixture
def catalogs(tmp_path):
    """Zones where uav-1..3 may all fly demo-zone-a, and an admitted SLAM fixture catalog."""

    zones = tmp_path / "zones"
    zones.mkdir()
    zone = json.loads((REPOSITORY_ROOT / "config/zones/demo-zone-a.json").read_text())
    zone["uav_ids"] = ["uav-1", "uav-2", "uav-3"]
    (zones / "demo-zone-a.json").write_text(json.dumps(zone))
    slam = tmp_path / "slam"
    write_slam(slam, slam_entry())
    return {"zones": zones, "slam": slam}


@pytest.fixture
def profile_settings(settings: Settings, catalogs) -> Settings:
    return Settings(
        database_url=settings.database_url,
        principals_file=settings.principals_file,
        data_dir=settings.data_dir,
        zones_dir=catalogs["zones"],
        slam_configs_dir=catalogs["slam"],
    )


@pytest.fixture
def principals(principals_file):
    store = PrincipalStore(principals_file)
    issued = {}
    for name, kind, uav in (
        ("operator", PrincipalKind.OPERATOR, None),
        ("agent", PrincipalKind.AGENT, None),
        ("uav-1", PrincipalKind.EXECUTOR, "uav-1"),
        ("uav-2", PrincipalKind.EXECUTOR, "uav-2"),
    ):
        issued[name] = store.add(kind, uav_id=uav)
    return issued


@pytest.fixture
def tokens(principals):
    return {name: token for name, (_, token) in principals.items()}


def open_client(settings: Settings, *, register: bool = True) -> TestClient:
    client = TestClient(create_app(settings))
    client.__enter__()
    if register:
        with client.app.state.database.unit_of_work() as session:
            for uav in ("uav-1", "uav-2", "uav-3"):
                add_uav(session, uav, model="gz_x500", namespace=uav.replace("-", "_"))
    return client


@pytest.fixture
def client(profile_settings, tmp_path):
    client = open_client(profile_settings)
    client.sequence = {}
    client.tmp_dir = tmp_path
    yield client
    client.__exit__(None, None, None)


def auth(tokens, who="operator"):
    return {"Authorization": f"Bearer {tokens[who]}"}


def settings_body(**overrides):
    return {
        "mode": "interactive",
        "uav_ids": ["uav-1"],
        "scenario": {"scene_id": "flood-dev-a", "variant": "baseline"},
        "reports": {"monitor_id": "demo", "sources": ["synthetic-ndrrmc"], "max_age_s": 3600},
        "slam": {"configuration_id": CONFIG_ID},
        **overrides,
    }


def create(client, tokens, name="Dev A", **settings_overrides):
    response = client.post(
        "/api/v1/run-profiles",
        json={"name": name, "settings": settings_body(**settings_overrides)},
        headers=auth(tokens),
    )
    assert response.status_code == 201, response.text
    return response.json()


def get(client, tokens, path, who="operator"):
    response = client.get(path, headers=auth(tokens, who))
    assert response.status_code == 200, response.text
    return response.json()


def document(**overrides):
    return {
        "format": "argus-run-profile",
        "schema_version": 1,
        "name": "Imported",
        "settings": settings_body(),
        **overrides,
    }


def check(client, tokens, body):
    response = client.post("/api/v1/run-profiles/check", json=body, headers=auth(tokens))
    assert response.status_code == 200, response.text
    return response.json()


def problems(client, tokens, **settings_overrides):
    result = check(client, tokens, document(settings=settings_body(**settings_overrides)))
    assert result["valid"] is False
    return {(p["path"], p["code"]) for p in result["problems"]}, result["problems"]


# --- profiles: operations and persistence -----------------------------------------------------


def test_profiles_persist_across_restart(profile_settings, tokens):
    first = open_client(profile_settings)
    created = create(first, tokens)
    first.__exit__(None, None, None)

    second = open_client(profile_settings, register=False)
    try:
        listed = get(second, tokens, "/api/v1/run-profiles")
        assert [p["profile_id"] for p in listed] == [created["profile_id"]]
        assert listed[0] == created
        assert listed[0]["problems"] == []
        assert listed[0]["settings"]["uav_ids"] == ["uav-1"]
    finally:
        second.__exit__(None, None, None)


def test_create_duplicate_rename_and_edit(client, tokens):
    profile = create(client, tokens)
    assert (profile["revision"], profile["origin"], profile["origin_ref"]) == (1, "created", None)
    path = f"/api/v1/run-profiles/{profile['profile_id']}"

    # Names are unique.
    again = client.post(
        "/api/v1/run-profiles",
        json={"name": "Dev A", "settings": settings_body()},
        headers=auth(tokens),
    )
    assert (again.status_code, again.json()["reason"]) == (409, "duplicate")

    copy = client.post(f"{path}/duplicate", headers=auth(tokens)).json()
    assert copy["name"] == "Dev A (copy)"
    assert copy["profile_id"] != profile["profile_id"]
    assert copy["settings"] == profile["settings"]
    assert copy["origin"] == "duplicated"
    assert copy["origin_ref"]["profile_id"] == profile["profile_id"]
    assert client.post(f"{path}/duplicate", headers=auth(tokens)).json()["name"] == (
        "Dev A (copy) (2)"
    )

    renamed = client.post(
        f"{path}/rename", json={"expected_revision": 1, "name": "Dev A flood"}, headers=auth(tokens)
    )
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["name"], renamed.json()["revision"]) == ("Dev A flood", 2)
    taken = client.post(
        f"{path}/rename",
        json={"expected_revision": 2, "name": "Dev A (copy)"},
        headers=auth(tokens),
    )
    assert (taken.status_code, taken.json()["reason"]) == (409, "duplicate")

    edited = client.put(
        f"{path}/settings",
        json={"expected_revision": 2, "settings": settings_body(uav_ids=["uav-2"])},
        headers=auth(tokens),
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()["revision"], edited.json()["settings"]["uav_ids"]) == (3, ["uav-2"])
    assert edited.json()["settings_sha256"] != profile["settings_sha256"]
    # The copy did not change with its source.
    assert (
        get(client, tokens, f"/api/v1/run-profiles/{copy['profile_id']}")["settings"]
        == (profile["settings"])
    )

    stale = client.put(
        f"{path}/settings",
        json={"expected_revision": 2, "settings": settings_body()},
        headers=auth(tokens),
    )
    assert (stale.status_code, stale.json()["reason"]) == (409, "stale_revision")
    same = client.put(
        f"{path}/settings",
        json={"expected_revision": 3, "settings": settings_body(uav_ids=["uav-2"])},
        headers=auth(tokens),
    )
    assert (same.status_code, same.json()["reason"]) == (409, "invalid_transition")
    unresolved = client.put(
        f"{path}/settings",
        json={"expected_revision": 3, "settings": settings_body(uav_ids=["uav-9"])},
        headers=auth(tokens),
    )
    assert (unresolved.status_code, unresolved.json()["reason"]) == (422, "unresolved_reference")
    assert "uav_ids[0]: missing: uav-9 is not a registered UAV" in unresolved.json()["detail"]


def test_only_the_operator_manages_profiles(client, tokens):
    profile = create(client, tokens)
    for who in ("agent", "uav-1"):
        assert client.get("/api/v1/run-profiles", headers=auth(tokens, who)).status_code == 403
        response = client.post(
            "/api/v1/run-profiles/import", json=document(), headers=auth(tokens, who)
        )
        assert response.status_code == 403
        response = client.get(
            f"/api/v1/run-profiles/{profile['profile_id']}/export", headers=auth(tokens, who)
        )
        assert response.status_code == 403


# --- JSON export / import ----------------------------------------------------------------------


def test_export_import_round_trip_is_a_separate_profile(client, tokens):
    profile = create(client, tokens)
    exported = get(client, tokens, f"/api/v1/run-profiles/{profile['profile_id']}/export")
    assert (exported["format"], exported["schema_version"]) == ("argus-run-profile", 1)
    assert set(exported) == {"format", "schema_version", "name", "settings", "exported_from"}
    assert exported["settings"] == profile["settings"]
    assert exported["exported_from"]["profile_id"] == profile["profile_id"]

    # The document survives a trip through a file.
    imported = client.post(
        "/api/v1/run-profiles/import",
        content=json.dumps(json.loads(json.dumps(exported))),
        headers=auth(tokens) | {"Content-Type": "application/json"},
    )
    assert imported.status_code == 201, imported.text
    imported = imported.json()
    assert imported["profile_id"] != profile["profile_id"]
    assert imported["name"] == "Dev A (2)"  # the name was taken: never overwritten
    assert (imported["origin"], imported["revision"]) == ("imported", 1)
    assert imported["origin_ref"]["profile_id"] == profile["profile_id"]
    assert imported["settings"] == profile["settings"]
    assert imported["settings_sha256"] == profile["settings_sha256"]

    re_exported = get(client, tokens, f"/api/v1/run-profiles/{imported['profile_id']}/export")
    assert re_exported["settings"] == exported["settings"]
    # Importing it again is yet another profile; the original is untouched.
    again = client.post("/api/v1/run-profiles/import", json=exported, headers=auth(tokens))
    assert again.json()["name"] == "Dev A (3)"
    assert get(client, tokens, f"/api/v1/run-profiles/{profile['profile_id']}") == profile
    assert len(get(client, tokens, "/api/v1/run-profiles")) == 3


def test_concurrent_imports_of_one_name_get_distinct_names(client, tokens, monkeypatch):
    create(client, tokens, name="Shared")
    started = threading.Event()
    real_insert = profiles_module._insert

    def slow_first(session, **kwargs):
        if not started.is_set():
            started.set()
            time.sleep(0.5)  # the second import arrives while this one holds its name
        return real_insert(session, **kwargs)

    monkeypatch.setattr(profiles_module, "_insert", slow_first)
    results = {}

    def submit(key):
        results[key] = client.post(
            "/api/v1/run-profiles/import", json=document(name="Shared"), headers=auth(tokens)
        )

    one = threading.Thread(target=submit, args=("one",))
    one.start()
    assert started.wait(10)
    two = threading.Thread(target=submit, args=("two",))
    two.start()
    one.join(30)
    two.join(30)
    assert {r.status_code for r in results.values()} == {201}
    assert sorted(r.json()["name"] for r in results.values()) == ["Shared (2)", "Shared (3)"]


@pytest.mark.parametrize(
    ("body", "reason", "fragment"),
    [
        (["not", "an", "object"], "malformed", "format: malformed"),
        (document(format="something-else"), "malformed", "not an argus-run-profile document"),
        (document(schema_version=2), "unsupported_version", "schema_version 2 is not supported"),
        (
            document(settings=settings_body(limits=LIMITS)),
            "malformed",
            "settings.limits: malformed: Extra inputs are not permitted",
        ),
        (
            document(settings=settings_body(max_altitude_m=6)),
            "malformed",
            "settings.max_altitude_m: malformed",
        ),
        (document(approval={"approved": True}), "malformed", "approval: malformed"),
        (document(settings=settings_body(mode="autonomous")), "malformed", "settings.mode"),
        (document(settings=settings_body(uav_ids=[])), "malformed", "settings.uav_ids"),
        (
            document(settings=settings_body(slam={"configuration_id": CONFIG_ID, "nFeatures": 2})),
            "malformed",
            "settings.slam.nFeatures",
        ),
    ],
)
def test_import_rejects_invalid_schemas(client, tokens, body, reason, fragment):
    response = client.post("/api/v1/run-profiles/import", json=body, headers=auth(tokens))
    assert response.status_code == 422, response.text
    assert response.json()["reason"] == reason
    assert fragment in response.json()["detail"]
    assert get(client, tokens, "/api/v1/run-profiles") == []


def test_profiles_never_carry_credentials(client, tokens):
    secret = "argus_" + "x" * 32
    for body, path in (
        (document(name=f"Bearer {secret}"), "name"),
        (document(token=secret), "token"),
        (document(settings=settings_body(api_key="sk-" + "y" * 20)), "settings.api_key"),
    ):
        response = client.post("/api/v1/run-profiles/import", json=body, headers=auth(tokens))
        assert response.status_code == 422, response.text
        assert path in response.json()["detail"]
        assert secret not in response.text  # the refusal names the field, not the value
    created = client.post(
        "/api/v1/run-profiles",
        json={"name": f"Bearer {secret}", "settings": settings_body()},
        headers=auth(tokens),
    )
    assert (created.status_code, created.json()["reason"]) == (422, "malformed")

    profile = create(client, tokens)
    exported = client.get(
        f"/api/v1/run-profiles/{profile['profile_id']}/export", headers=auth(tokens)
    )
    assert redact(exported.json()) == exported.json()
    assert tokens["operator"] not in exported.text


# --- references --------------------------------------------------------------------------------


def test_unresolved_references_are_reported_specifically(client, tokens):
    with client.app.state.database.unit_of_work() as session:
        add_uav(session, "uav-4", model="gz_x500", namespace="uav_4")
        retire_uav(session, "uav-4")
    cases = [
        ({"uav_ids": ["uav-9"]}, ("uav_ids[0]", "missing"), "uav-9 is not a registered UAV"),
        ({"uav_ids": ["uav-4"]}, ("uav_ids[0]", "missing"), "uav-4 is not a registered UAV"),
        ({"uav_ids": ["uav-1", "uav-2"]}, ("uav_ids", "unsupported"), "support 1"),
        ({"mode": "replay"}, ("mode", "unsupported"), "replay runs"),
        (
            {"scenario": {"scene_id": "flood-dev-z"}},
            ("scenario.scene_id", "missing"),
            "no flood scene 'flood-dev-z'",
        ),
        (
            {"scenario": {"scene_id": "flood-eval-a"}},
            ("scenario.scene_id", "unsupported"),
            "development scenes only",
        ),
        (
            {"scenario": {"scene_id": "flood-dev-b", "variant": "foggy"}},
            ("scenario.variant", "unsupported"),
            "variant 'foggy'",
        ),
        (
            {"reports": {"monitor_id": "nowhere"}},
            ("reports.monitor_id", "missing"),
            "no report monitor 'nowhere'",
        ),
        (
            {"reports": {"monitor_id": "demo", "sources": ["twitter"]}},
            ("reports.sources", "unsupported"),
            "source 'twitter' is not allowed by monitor demo",
        ),
        (
            {"reports": {"monitor_id": "demo", "zone_ids": ["zone-b"]}},
            ("reports.zone_ids", "missing"),
            "not in the zone catalog",
        ),
        (
            {"reports": {"monitor_id": "demo", "max_age_s": 86400}},
            ("reports.max_age_s", "unsupported"),
            "exceeds monitor demo's 21600 s window",
        ),
        (
            {"slam": {"configuration_id": "vins-fusion-v1"}},
            ("slam.configuration_id", "missing"),
            "no SLAM configuration 'vins-fusion-v1'",
        ),
    ]
    for overrides, key, fragment in cases:
        found, listed = problems(client, tokens, **overrides)
        assert key in found, (overrides, listed)
        assert any(fragment in p["detail"] for p in listed), (overrides, listed)
        response = client.post(
            "/api/v1/run-profiles/import",
            json=document(settings=settings_body(**overrides)),
            headers=auth(tokens),
        )
        assert (response.status_code, response.json()["reason"]) == (422, "unresolved_reference")
        assert f"{key[0]}: {key[1]}" in response.json()["detail"]
    # Several problems are all reported at once.
    found, _ = problems(
        client,
        tokens,
        uav_ids=["uav-9"],
        slam={"configuration_id": "nope"},
        scenario={"scene_id": "flood-eval-a"},
    )
    assert found == {
        ("uav_ids[0]", "missing"),
        ("slam.configuration_id", "missing"),
        ("scenario.scene_id", "unsupported"),
    }
    assert get(client, tokens, "/api/v1/run-profiles") == []


def test_slam_configuration_must_be_admitted_supported_and_pinned(client, tokens, catalogs):
    slam = catalogs["slam"]
    for entry, key, fragment in (
        (
            slam_entry(admission={"status": "pending", "issue": 91, "evidence": None}),
            ("slam.configuration_id", "not_admitted"),
            "admission is pending (#91)",
        ),
        (
            slam_entry(admission={"status": "admitted", "evidence": "docs/evidence/nope.md"}),
            ("slam.configuration_id", "invalid"),
            "without an existing evidence record",
        ),
        (
            slam_entry(pipeline="kimera_vio"),
            ("slam.configuration_id", "unsupported"),
            "pipeline kimera_vio",
        ),
        (
            slam_entry(
                files=[{"role": "rig", "path": PINNED["rig"], "sha256": "sha256:" + "0" * 64}]
            ),
            ("slam.files.rig", "invalid"),
            "but the configuration pins sha256:000",
        ),
        (
            slam_entry(
                files=[
                    {
                        "role": "pins",
                        "path": "experiments/slam/missing.json",
                        "sha256": "sha256:" + "1" * 64,
                    }
                ]
            ),
            ("slam.files.pins", "missing"),
            "pinned file experiments/slam/missing.json is missing",
        ),
        (
            slam_entry(
                files=[{"role": "pins", "path": "../outside.json", "sha256": "sha256:" + "1" * 64}]
            ),
            ("slam.configuration_id", "invalid"),
            "inside the repository",
        ),
    ):
        write_slam(slam, entry)
        found, listed = problems(client, tokens)
        assert key in found, listed
        assert any(fragment in p["detail"] for p in listed), listed
    write_slam(slam, slam_entry())
    assert check(client, tokens, document()) == {"valid": True, "problems": []}


def test_the_shipped_orbslam3_configuration_is_pinned_and_admitted(profile_settings):
    """The real catalog entry's files match their pins, and #91's evidence admits it."""

    from argus_backend.features.runs.slam_catalog import resolve_slam

    resolved, found = resolve_slam(CONFIG_ID, REPOSITORY_ROOT / "config" / "slam")
    assert found == []
    assert resolved is not None


def test_scenario_variants_match_the_scene_generator():
    path = REPOSITORY_ROOT / "simulation/scripts/generate_flood_scene.py"
    spec = importlib.util.spec_from_file_location("generate_flood_scene_for_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.VARIANTS == VARIANTS


def test_an_offline_registered_uav_imports(client, tokens):
    """No telemetry at all: registration is enough; live readiness is #97's run-start check."""

    response = client.post("/api/v1/run-profiles/import", json=document(), headers=auth(tokens))
    assert response.status_code == 201, response.text
    assert get(client, tokens, "/api/v1/fleet")["uavs"][0]["fresh"] is False


def test_saving_and_importing_start_nothing_and_authorize_nothing(client, tokens, monkeypatch):
    def no_process(*args, **kwargs):
        raise AssertionError("a profile operation started a process")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    profile = create(client, tokens)
    client.post("/api/v1/run-profiles/import", json=document(), headers=auth(tokens))
    client.post(f"/api/v1/run-profiles/{profile['profile_id']}/duplicate", headers=auth(tokens))
    get(client, tokens, f"/api/v1/run-profiles/{profile['profile_id']}")
    assert client.get("/api/v1/runs/active", headers=auth(tokens)).status_code == 404
    assert get(client, tokens, "/api/v1/runs") == []
    assert get(client, tokens, "/api/v1/missions") == []
    # A profile has no mission limits or approval to grant.
    assert set(profile["settings"]) == {"mode", "uav_ids", "scenario", "reports", "slam"}


# --- configured runs ---------------------------------------------------------------------------


def start_run(client, tokens, profile=None, **extra):
    """Start a run; with a profile, first prepare and (in a controlled way) launch it (#97)."""

    body = {"label": "configured"} | extra
    if profile is not None:
        body["profile_id"] = profile["profile_id"]
        prepared = prepare(client, tokens, profile)
        if prepared.status_code == 200:
            launch(client, tokens, client.tmp_dir, prepared.json())
            body.setdefault("launch_sha256", prepared.json()["launch_sha256"])
    return client.post("/api/v1/runs", json=body, headers=auth(tokens))


def test_a_configured_run_keeps_its_snapshot_after_profile_edits(client, tokens):
    profile = create(client, tokens)
    response = start_run(client, tokens, profile, profile_revision=1)
    assert response.status_code == 201, response.text
    run = response.json()
    assert (run["profile_id"], run["participant_uav_ids"]) == (profile["profile_id"], ["uav-1"])

    configuration = get(client, tokens, f"/api/v1/runs/{run['run_id']}/configuration", "agent")
    snapshot = configuration["configuration"]
    assert snapshot["profile"]["revision"] == 1
    assert snapshot["profile"]["settings_sha256"] == profile["settings_sha256"]
    assert snapshot["participants"] == [
        {"uav_id": "uav-1", "model": "gz_x500", "namespace": "uav_1"}
    ]
    assert snapshot["scenario"]["world_name"] == "flood_dev_a_baseline"
    assert snapshot["scenario"]["config_sha256"] == sha256("simulation/scenes/flood-dev-a.json")
    assert snapshot["reports"]["monitor_sha256"] == sha256("config/monitors/demo.json")
    assert (snapshot["reports"]["sources"], snapshot["reports"]["zone_ids"]) == (
        ["synthetic-ndrrmc"],
        ["demo-zone-a"],
    )
    assert snapshot["reports"]["max_age_s"] == 3600
    assert snapshot["slam"]["configuration_id"] == CONFIG_ID
    assert {f["role"]: f["sha256"] for f in snapshot["slam"]["files"]} == {
        role: sha256(path) for role, path in PINNED.items()
    }
    before = get(client, tokens, f"/api/v1/runs/{run['run_id']}/export")
    assert before["configuration"] == configuration

    # Edit and rename the profile while the run is active, then after it ends.
    edited = client.put(
        f"/api/v1/run-profiles/{profile['profile_id']}/settings",
        json={
            "expected_revision": 1,
            "settings": settings_body(uav_ids=["uav-2"], scenario={"scene_id": "flood-dev-b"}),
        },
        headers=auth(tokens),
    )
    assert edited.status_code == 200, edited.text
    assert get(client, tokens, "/api/v1/runs/active")["participant_uav_ids"] == ["uav-1"]
    client.post(f"/api/v1/runs/{run['run_id']}/end", headers=auth(tokens))
    client.post(
        f"/api/v1/run-profiles/{profile['profile_id']}/rename",
        json={"expected_revision": 2, "name": "Renamed"},
        headers=auth(tokens),
    )
    after = get(client, tokens, f"/api/v1/runs/{run['run_id']}/export")
    assert after["configuration"] == configuration
    assert after["run"]["participant_uav_ids"] == ["uav-1"]
    configured = [e for e in after["events"] if e["event_type"] == "RunConfigured"]
    assert configured[0]["payload"]["configuration_sha256"] == configuration["configuration_sha256"]

    # The new setup takes a new run.
    second = start_run(client, tokens, profile).json()
    assert second["participant_uav_ids"] == ["uav-2"]
    snapshot = get(client, tokens, f"/api/v1/runs/{second['run_id']}/configuration")
    assert snapshot["profile_revision"] == 3
    assert snapshot["configuration"]["scenario"]["scene_id"] == "flood-dev-b"


def test_configured_run_start_refuses_stale_or_unresolved_profiles(client, tokens, catalogs):
    profile = create(client, tokens)
    stale = start_run(client, tokens, profile, profile_revision=2)
    assert (stale.status_code, stale.json()["reason"]) == (409, "stale_revision")
    unknown = start_run(client, tokens, {"profile_id": str(uuid4())})
    assert (unknown.status_code, unknown.json()["reason"]) == (422, "unresolved_reference")
    # A pinned file that changed since saving blocks the start; nothing is substituted.
    entry = slam_entry()
    entry["files"][0]["sha256"] = "sha256:" + "2" * 64
    write_slam(catalogs["slam"], entry)
    changed = start_run(client, tokens, profile)
    assert (changed.status_code, changed.json()["reason"]) == (422, "unresolved_reference")
    assert "slam.files.pins: invalid" in changed.json()["detail"]
    assert get(client, tokens, "/api/v1/runs") == []
    listed = get(client, tokens, f"/api/v1/run-profiles/{profile['profile_id']}")
    assert [(p["path"], p["code"]) for p in listed["problems"]] == [("slam.files.pins", "invalid")]


def test_unconfigured_runs_keep_m1_behaviour(client, tokens):
    run = start_run(client, tokens).json()
    assert (run["profile_id"], run["participant_uav_ids"]) == (None, None)
    response = client.get(f"/api/v1/runs/{run['run_id']}/configuration", headers=auth(tokens))
    assert response.status_code == 404
    assert get(client, tokens, f"/api/v1/runs/{run['run_id']}/export")["configuration"] is None
    seed_report(client.app)
    # Any zone-permitted UAV may be named, as in M1.
    assert propose(client, tokens, "uav-2").status_code == 201


def test_snapshot_rows_are_immutable(client, tokens):
    profile = create(client, tokens)
    run = start_run(client, tokens, profile).json()
    with client.app.state.database.engine.connect() as connection:
        for statement in (
            "UPDATE run_configurations SET profile_revision = 9",
            "DELETE FROM run_configurations",
            "UPDATE run_participants SET uav_id = 'uav-2'",
            "DELETE FROM run_participants",
        ):
            with pytest.raises(IntegrityError, match="immutable"):
                connection.execute(text(statement))
            connection.rollback()
    assert get(client, tokens, "/api/v1/runs/active")["participant_uav_ids"] == ["uav-1"]
    assert get(client, tokens, f"/api/v1/runs/{run['run_id']}/configuration")


# --- participant enforcement across every mission resource path --------------------------------


def telemetry(client, tokens, uav):
    """Fresh, healthy, available telemetry: only run membership can make the UAV ineligible."""

    client.sequence[uav] = client.sequence.get(uav, 0) + 1
    body = {
        "sequence": client.sequence[uav],
        "px4_timestamp_us": client.sequence[uav] * 1_000_000,
        "position": {"frame_id": "mission_enu", "east_m": 0.0, "north_m": 0.0, "up_m": 0.0},
        "speed_m_s": 0.0,
        "battery_pct": 97.0,
        "armed": False,
        "landed": True,
        "flight_mode": "POSCTL",
        "health_ok": True,
        "preflight_ok": True,
        "execution_id": None,
    }
    response = client.post(
        f"/api/v1/executors/{uav}/telemetry", json=body, headers=auth(tokens, uav)
    )
    assert response.status_code == 200, response.text


def proposal_body(uav, report_id=REPORT_ID):
    return {
        "schema_version": 1,
        "proposal_id": str(uuid4()),
        "objective": "Search demo zone A",
        "zone_id": "demo-zone-a",
        "eligible_uav_ids": [uav],
        "requested_task_classes": ["zone_survey"],
        "requested_limits": LIMITS,
        "source_report_ids": [str(report_id)],
        "rationale": "Synthetic report.",
        "proposed_at": "2026-11-04T08:00:00Z",
    }


def spec_body(uav):
    return {
        "objective": "Operator survey of zone A",
        "zone_id": "demo-zone-a",
        "uav_ids": [uav],
        "task_classes": ["zone_survey"],
        "limits": LIMITS,
    }


def manual_body(uav):
    return spec_body(uav) | {"source_report_ids": [str(REPORT_ID)]}


def propose(client, tokens, uav, report_id=REPORT_ID):
    return client.post(
        "/api/v1/missions/proposals",
        json=proposal_body(uav, report_id),
        headers=auth(tokens, "agent"),
    )


def mission_action(client, tokens, mission, action, body):
    return client.post(
        f"/api/v1/missions/{mission['mission_id']}/{action}", json=body, headers=auth(tokens)
    )


def approve(client, tokens, mission):
    revision = mission["revisions"][-1]
    return mission_action(
        client,
        tokens,
        mission,
        "approve",
        {
            "expected_revision": revision["revision"],
            "authorization_hash": revision["authorization_hash"],
        },
    )


def configured_run(client, tokens, uav_ids=("uav-1",)):
    profile = create(client, tokens, name=f"Run {'+'.join(uav_ids)}", uav_ids=list(uav_ids))
    response = start_run(client, tokens, profile)
    assert response.status_code == 201, response.text
    seed_report(client.app)
    for uav in ("uav-1", "uav-2"):
        telemetry(client, tokens, uav)
    return response.json()


def refused(response, status=422):
    assert response.status_code == status, response.text
    assert response.json()["reason"] == "not_run_participant", response.text
    assert "requires a new run" in response.json()["detail"]


def test_a_registered_healthy_zone_permitted_outsider_is_refused_everywhere(client, tokens):
    """uav-2 is registered, zone-permitted, fresh and available, but not a run participant."""

    # Missions from an earlier, unconfigured run name uav-2 in every lifecycle state.
    earlier = start_run(client, tokens).json()
    seed_report(client.app, EARLIER_REPORT)
    deferred = propose(client, tokens, "uav-2", EARLIER_REPORT).json()
    assert (
        mission_action(
            client, tokens, deferred, "review", {"action": "defer", "expected_revision": 1}
        ).status_code
        == 200
    )
    pending = propose(client, tokens, "uav-2", EARLIER_REPORT).json()
    approved = propose(client, tokens, "uav-2", EARLIER_REPORT).json()
    assert approve(client, tokens, approved).status_code == 200
    client.post(f"/api/v1/runs/{earlier['run_id']}/end", headers=auth(tokens))

    run = configured_run(client, tokens, ("uav-1",))
    assert run["participant_uav_ids"] == ["uav-1"]
    fleet = {u["uav_id"]: u for u in get(client, tokens, "/api/v1/fleet")["uavs"]}
    assert fleet["uav-2"]["availability"] == "available"

    # Proposal and manual creation.
    refused(propose(client, tokens, "uav-2"))
    refused(client.post("/api/v1/missions/manual", json=manual_body("uav-2"), headers=auth(tokens)))
    # Review: modifying a participant mission to the outsider.
    own = propose(client, tokens, "uav-1").json()
    refused(
        mission_action(
            client,
            tokens,
            own,
            "review",
            {"action": "modify", "expected_revision": 1, "mission": spec_body("uav-2")},
        )
    )
    # Review: reopening, approving and dispatching missions that name the outsider.
    refused(
        mission_action(
            client, tokens, deferred, "review", {"action": "reopen", "expected_revision": 1}
        ),
        409,
    )
    refused(approve(client, tokens, pending), 409)
    refused(mission_action(client, tokens, approved, "dispatch", {"expected_revision": 1}), 409)
    # Withdrawing authority stays possible.
    assert (
        mission_action(
            client, tokens, pending, "review", {"action": "reject", "expected_revision": 1}
        ).status_code
        == 200
    )
    # Nothing reached the outsider.
    commands = client.post("/api/v1/executors/uav-2/commands/claim", headers=auth(tokens, "uav-2"))
    assert commands.json()["command"] is None


def test_participants_remain_eligible_subject_to_normal_authorization(client, tokens, monkeypatch):
    """A two-UAV participant set (count limit lifted for this test, as M4 will): a mission may
    use a subset; an outsider (uav-3) is refused; approval is still required to dispatch."""

    monkeypatch.setattr(resolution, "MAX_PARTICIPANTS", 2)
    run = configured_run(client, tokens, ("uav-1", "uav-2"))
    assert run["participant_uav_ids"] == ["uav-1", "uav-2"]
    telemetry(client, tokens, "uav-1")

    mission = propose(client, tokens, "uav-1")
    assert mission.status_code == 201, mission.text
    mission = mission.json()
    manual = client.post("/api/v1/missions/manual", json=manual_body("uav-2"), headers=auth(tokens))
    assert manual.status_code == 201, manual.text
    refused(propose(client, tokens, "uav-3"))

    # Membership is not authority: an unapproved participant mission cannot dispatch.
    unapproved = mission_action(client, tokens, mission, "dispatch", {"expected_revision": 1})
    assert (unapproved.status_code, unapproved.json()["reason"]) == (409, "invalid_transition")
    # Modifying to the other participant is allowed and needs a new approval.
    modified = mission_action(
        client,
        tokens,
        mission,
        "review",
        {"action": "modify", "expected_revision": 1, "mission": spec_body("uav-2")},
    )
    assert modified.status_code == 200, modified.text
    modified = mission_action(
        client,
        tokens,
        mission,
        "review",
        {"action": "modify", "expected_revision": 2, "mission": spec_body("uav-1")},
    ).json()
    assert approve(client, tokens, modified).status_code == 200
    dispatched = mission_action(client, tokens, modified, "dispatch", {"expected_revision": 3})
    assert dispatched.status_code == 200, dispatched.text
    assert dispatched.json()["executions"][0]["uav_id"] == "uav-1"


def test_openclaw_context_is_scoped_to_the_participants(client, tokens, principals):
    run = configured_run(client, tokens, ("uav-1",))
    agent = principals["agent"][0]
    state = client.app.state
    tools = Toolbox(
        state.database, state.zones, state.settings, UUID(run["run_id"]), agent, datetime.now(UTC)
    )
    assert tools.participants() == frozenset({"uav-1"})
    assert {z["zone_id"]: z["uav_ids"] for z in tools.zones_summary()} == {"demo-zone-a": ["uav-1"]}
    assert [u["uav_id"] for u in tools.fleet()] == ["uav-1"]
    outcome = tools.call(
        "submit_proposal",
        {
            "objective": "Search zone A",
            "zone_id": "demo-zone-a",
            "uav_id": "uav-2",
            "requested_limits": LIMITS,
            "source_report_ids": [str(REPORT_ID)],
            "rationale": "Synthetic report.",
        },
    )
    assert outcome.decision == "refused"
    assert json.loads(outcome.output)["error"] == "not_run_participant"


def test_the_unconfigured_openclaw_context_is_unchanged(client, tokens, principals):
    run = start_run(client, tokens).json()
    state = client.app.state
    tools = Toolbox(
        state.database,
        state.zones,
        state.settings,
        UUID(run["run_id"]),
        principals["agent"][0],
        datetime.now(UTC),
    )
    assert tools.participants() is None
    assert tools.zones_summary()[0]["uav_ids"] == ["uav-1", "uav-2", "uav-3"]
    assert [u["uav_id"] for u in tools.fleet()] == ["uav-1", "uav-2", "uav-3"]


def test_the_default_catalog_directories_exist():

    defaults = Settings(database_url="sqlite://")
    for directory in (
        defaults.zones_dir,
        defaults.monitors_dir,
        defaults.scenes_dir,
        defaults.slam_configs_dir,
    ):
        assert directory.is_dir(), directory


# --- no SLAM (#190) ------------------------------------------------------------------------------

ORBSLAM3_SETTINGS_SHA256 = "sha256:9f88a604e9af0912cb0acd71113fa74e0701f6d26c6965e25031ab3eeda575e0"
"""``settings_body()``'s hash as main computed it before #190 (df56103)."""


def test_no_slam_is_a_profile_choice_and_the_default_for_new_profiles(client, tokens, catalogs):
    without = settings_body()
    del without["slam"]
    response = client.post(
        "/api/v1/run-profiles",
        json={"name": "No SLAM", "settings": without},
        headers=auth(tokens),
    )
    assert response.status_code == 201, response.text
    profile = response.json()
    assert profile["settings"]["slam"] is None and profile["problems"] == []
    explicit = create(client, tokens, name="Explicit", slam=None)
    assert explicit["settings_sha256"] == profile["settings_sha256"]

    # Resolution skips the SLAM catalog: a broken entry there does not touch this profile.
    entry = slam_entry()
    entry["files"][0]["sha256"] = "sha256:" + "2" * 64
    write_slam(catalogs["slam"], entry)
    assert get(client, tokens, f"/api/v1/run-profiles/{profile['profile_id']}")["problems"] == []

    exported = get(client, tokens, f"/api/v1/run-profiles/{profile['profile_id']}/export")
    assert exported["settings"]["slam"] is None
    imported = client.post("/api/v1/run-profiles/import", json=exported, headers=auth(tokens))
    assert imported.status_code == 201 and imported.json()["settings"]["slam"] is None

    run = start_run(client, tokens, profile)
    assert run.status_code == 201, run.text
    snapshot = get(client, tokens, f"/api/v1/runs/{run.json()['run_id']}/configuration")
    assert snapshot["configuration"]["slam"] is None
    assert snapshot["configuration"]["profile"]["settings"]["slam"] is None


def test_an_orbslam3_profile_keeps_its_selection_and_hash(client, tokens):
    profile = create(client, tokens)
    assert profile["settings"]["slam"] == {"configuration_id": CONFIG_ID}
    assert profile["settings_sha256"] == ORBSLAM3_SETTINGS_SHA256
    run = start_run(client, tokens, profile)
    assert run.status_code == 201, run.text
    snapshot = get(client, tokens, f"/api/v1/runs/{run.json()['run_id']}/configuration")
    assert snapshot["configuration"]["slam"]["configuration_id"] == CONFIG_ID
