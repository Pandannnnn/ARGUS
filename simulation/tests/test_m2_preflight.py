"""DOC-M2RUN01 (#164): the M2 preflight catches each drift problem and names its fix.

Every test builds a controlled checkout and machine under tmp_path: the real scene configs,
generator, pins and ROS package sources are copied in, and the installs, builds, caches and
weights are fakes. The first block reproduces the four problems of 2026-12-11.
"""

import http.server
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "m2_preflight", ROOT / "simulation/scripts/m2_preflight.py"
)
assert spec is not None and spec.loader is not None
pre = importlib.util.module_from_spec(spec)
sys.modules["m2_preflight"] = pre
spec.loader.exec_module(pre)

COPIED = (
    "simulation/scenes",
    "simulation/scripts/generate_flood_scene.py",
    "docker/cache-scene-assets.py",
    "experiments/slam/orbslam3/pins.json",
    "config/vlm",
    "config/detection",
    "runtime/ros2_ws/src/argus_executor",
    "runtime/ros2_ws/src/argus_bringup",
    "runtime/ros2_ws/src/argus_slam",
)
HARMONIC = "/usr/lib/x86_64-linux-gnu/gz-rendering-8/engine-plugins/libgz-rendering8-ogre2.so"


def install_package(source: Path, install: Path, package: str) -> None:
    """A colcon (non-symlink) install of an ament_python package: copies of the source."""

    site = install / package / "lib/python3.12/site-packages" / package
    shutil.copytree(source / package, site, ignore=shutil.ignore_patterns("__pycache__"))
    if (source / "launch").is_dir():
        shutil.copytree(source / "launch", install / package / "share" / package / "launch")


def touch(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def gateway():
    """A local HTTP server standing in for the OpenClaw gateway (any answer means up)."""

    server = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def setup(tmp_path, gateway, monkeypatch):
    """A correct setup: every check passes."""

    root = tmp_path / "checkout"
    for relative in COPIED:
        source = ROOT / relative
        if source.is_dir():
            shutil.copytree(source, root / relative, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, root / relative)
    touch(root / ".venv/bin/python")
    touch(root / "apps/dashboard/node_modules/.bin/vite")
    data, deps, home = tmp_path / "data", tmp_path / "deps", tmp_path / "home"

    # The scene, generated with the Harmonic environment (gpu_render_env.sh sets the plugin).
    monkeypatch.setenv("ARGUS_GZ_RENDER_PLUGIN", HARMONIC)
    generator = pre.load_script(root, "gen", "simulation/scripts/generate_flood_scene.py")
    generator.generate(
        root / "simulation/scenes/flood-dev-a.json",
        "baseline",
        data / "scenes",
        data / "evaluation/scenes",
        None,
    )
    # The Fuel cache, prepared as docker/cache-scene-assets.py leaves it.
    cache = pre.load_script(root, "cache", "docker/cache-scene-assets.py")
    for asset in json.loads((root / "simulation/scenes/assets.json").read_text())[
        "people"
    ].values():
        directory = cache.model_directory(data / "fuel", asset["uri"])
        touch(directory / "model.config")
        touch(directory / "model.sdf", "<sdf version='1.9'><model name='p'/></sdf>")
        if asset.get("excluded_includes"):
            touch(directory / "argus-source.json", "{}")
    # The executor workspace and the ORB-SLAM3 builds, current.
    ros_install = tmp_path / "ros2_install"
    touch(ros_install / "setup.bash")
    for package in ("argus_executor", "argus_bringup"):
        install_package(root / "runtime/ros2_ws/src" / package, ros_install, package)
    slam_install = deps / "orbslam3/argus_install"
    touch(slam_install / "setup.bash")
    touch(slam_install / "argus_slam/lib/argus_slam/orbslam3_adapter")
    install_package(root / "runtime/ros2_ws/src/argus_slam", slam_install, "argus_slam")
    orb = deps / "orbslam3/ORB_SLAM3"
    touch(orb / "lib/libORB_SLAM3.so")
    touch(orb / "Vocabulary/ORBvoc.txt")
    node = touch(deps / "orbslam3/node_ws/install/history_probe")
    for relative in (
        "PX4-Autopilot/build/px4_sitl_default/bin/px4",
        "xrce-install/bin/MicroXRCEAgent",
        "ws_px4/install/setup.bash",
    ):
        touch(deps / relative)
    # Pinned weights.
    vlm = home / "models/vlm"
    det = home / "models/det"
    for folder, config in ((vlm, pre.vlm_model_config(root)), (det, root / pre.DETECTOR_CONFIG)):
        for name in json.loads(config.read_text())["model"]["files"]:
            touch(folder / name)
    token = touch(home / ".openclaw-argus/argus-gateway.token", "secret-token\n")
    return pre.Setup(
        root=root,
        data=data,
        scene_id="flood-dev-a",
        variant="baseline",
        ros_install=ros_install,
        deps=deps,
        orb_node=node,
        slam_install=slam_install,
        vlm_weights=vlm,
        detector_weights=det,
        python=root / ".venv/bin/python",
        openclaw_url=gateway,
        gateway_token=token,
        heavy_lock=tmp_path / "heavy.lock",
        harmonic_plugins=[HARMONIC],
        ros_setup=touch(tmp_path / "opt-ros/setup.bash"),
        ports=(free_port(), free_port()),
        disk_paths=(data,),
        min_free_gb=0,
        interfaces=["lo", "eth0"],
        processes=[],
        own_fds=[],
        node_source_epoch=node.stat().st_mtime - 3600,
        model_probe=lambda _python: 0,
        slam="orbslam3",  # every check; no SLAM (the default) skips the ORB-SLAM3 build
    )


def problems(setup, check: str) -> list:
    return [p for p in pre.run_checks(setup, out=io.StringIO()) if p.check == check]


def test_a_correct_setup_passes(setup):
    out = io.StringIO()
    assert pre.run_checks(setup, out=out) == []
    assert out.getvalue().count("ok    ") == len(pre.CHECKS)
    assert "FAIL" not in out.getvalue()


# ---------------------------------------------------------------- the four problems of 2026-12-11


def test_an_installed_executor_older_than_its_source_is_refused(setup):
    # The owner's install predated #97's runtime report: an installed module differs.
    installed = next(
        (setup.ros_install / "argus_executor/lib").glob("python3*/site-packages/argus_executor")
    )
    module = sorted(installed.glob("*.py"))[-1]
    module.write_text(module.read_text() + "\n# an older build\n")
    (found,) = problems(setup, "executor install")
    assert "does not match this checkout's source" in found.detail
    assert module.name in found.detail
    assert "colcon build --packages-select argus_bringup argus_executor" in found.fix


def test_an_executor_module_missing_from_the_install_is_refused(setup):
    installed = next(
        (setup.ros_install / "argus_executor/lib").glob("python3*/site-packages/argus_executor")
    )
    victim = sorted(installed.glob("*.py"))[0]
    victim.unlink()
    (found,) = problems(setup, "executor install")
    assert f"{victim.name} is not installed" in found.detail


def test_an_executor_launch_file_change_is_refused(setup):
    launch = setup.ros_install / "argus_executor/share/argus_executor/launch/executor.launch.py"
    launch.write_text("# stale\n")
    (found,) = problems(setup, "executor install")
    assert "executor.launch.py differs" in found.detail


def test_a_scene_generated_without_the_harmonic_plugin_is_refused(setup, monkeypatch):
    # Generated without gpu_render_env.sh: the Sensors system names plain `ogre2`, which
    # resolves to Jetty's plugin when Jetty is installed ("Found no render engine plugins").
    monkeypatch.delenv("ARGUS_GZ_RENDER_PLUGIN")
    generator = pre.load_script(setup.root, "gen2", "simulation/scripts/generate_flood_scene.py")
    shutil.rmtree(setup.data / "scenes")
    generator.generate(
        setup.root / "simulation/scenes/flood-dev-a.json",
        "baseline",
        setup.data / "scenes",
        setup.data / "evaluation/scenes",
        None,
    )
    (found,) = problems(setup, "scene")
    assert "'ogre2', not the Harmonic render plugin" in found.detail
    assert "Found no render engine plugins" in found.detail
    assert "source simulation/scripts/gz_harmonic_env.sh" in found.fix
    assert "source simulation/scripts/gpu_render_env.sh" in found.fix
    assert "generate_flood_scene.py simulation/scenes/flood-dev-a.json" in found.fix


def test_a_missing_model_extra_is_refused(setup):
    setup.model_probe = lambda _python: 1
    (found,) = problems(setup, "model extra")
    assert "torch/transformers are not importable" in found.detail
    assert found.fix == "uv sync --frozen --all-packages --extra model"


def test_the_model_probe_reports_a_failed_import(tmp_path):
    fake = touch(tmp_path / "python", "#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    assert pre.run_model_probe(fake) == 1
    assert pre.run_model_probe(tmp_path / "missing-python") == 1


def test_torch_without_cuda_is_refused(setup):
    setup.model_probe = lambda _python: 3
    (found,) = problems(setup, "model extra")
    assert "sees no CUDA GPU" in found.detail


def test_a_missing_fuel_cache_is_refused(setup):
    shutil.rmtree(setup.data / "fuel")
    found = problems(setup, "people models")
    people = json.loads((setup.root / "simulation/scenes/assets.json").read_text())["people"]
    assert len(found) == len(people)
    assert all(
        "docker/cache-scene-assets.py --assets simulation/scenes/assets.json" in p.fix
        for p in found
    )
    assert any("rescue_randy_sitting: no model.config, model.sdf" in p.detail for p in found)


def test_an_unprepared_person_model_is_refused(setup):
    cache = pre.load_script(setup.root, "cache2", "docker/cache-scene-assets.py")
    assets = json.loads((setup.root / "simulation/scenes/assets.json").read_text())["people"]
    asset = assets["rescue_randy_sitting"]
    directory = cache.model_directory(setup.data / "fuel", asset["uri"])
    (directory / "argus-source.json").unlink()
    (found,) = problems(setup, "people models")
    assert "is not prepared" in found.detail


# ---------------------------------------------------------------- the other required checks


def test_a_stale_scene_is_refused(setup):
    manifest = setup.scene_dir / "manifest.json"
    data = json.loads(manifest.read_text())
    data["config_sha256"] = "sha256:" + "0" * 64
    manifest.write_text(json.dumps(data))
    (found,) = problems(setup, "scene")
    assert "out of date: its scene config changed" in found.detail


def test_a_missing_scene_is_refused(setup):
    shutil.rmtree(setup.scene_dir)
    (found,) = problems(setup, "scene")
    assert "has no flood_dev_a_baseline.sdf" in found.detail
    assert f"--out {setup.data}/scenes" in found.fix  # ARGUS_DATA is not <checkout>/data here


def test_the_sealed_evaluation_scene_is_refused(setup):
    setup.scene_id = "flood-eval-a"
    (found,) = problems(setup, "scene")
    assert "sealed evaluation layout" in found.detail


def test_a_missing_orbslam3_build_is_refused(setup):
    setup.orb_node.unlink()
    shutil.rmtree(setup.slam_install)
    found = problems(setup, "orb-slam3")
    assert {p.detail.split(" ")[0] for p in found} == {"missing", "no"}
    assert all("experiments/slam/orbslam3/scripts/build.sh" in p.fix for p in found)


def test_an_orbslam3_node_older_than_its_source_is_refused(setup):
    setup.node_source_epoch = setup.orb_node.stat().st_mtime + 60
    (found,) = problems(setup, "orb-slam3")
    assert "built before the last change to its source" in found.detail


def test_an_adapter_install_that_differs_from_the_source_is_refused(setup):
    installed = next(
        (setup.slam_install / "argus_slam/lib").glob("python3*/site-packages/argus_slam")
    )
    module = next(installed.rglob("node.py"))
    module.write_text("# older\n")
    (found,) = problems(setup, "orb-slam3")
    assert "does not match this checkout's source" in found.detail
    assert "ARGUS_SLAM_INSTALL" in found.fix


@pytest.mark.parametrize(
    ("check", "attribute", "variable"),
    [
        ("vlm weights", "vlm_weights", "ARGUS_VLM_WEIGHTS"),
        ("detector weights", "detector_weights", "ARGUS_DETECTOR_WEIGHTS"),
    ],
)
def test_missing_weights_are_refused(setup, check, attribute, variable):
    folder = getattr(setup, attribute)
    (folder / "model.safetensors").unlink()
    (found,) = problems(setup, check)
    assert "lacks model.safetensors" in found.detail
    assert variable in found.fix
    shutil.rmtree(folder)
    (found,) = problems(setup, check)
    assert "does not exist" in found.detail


def test_a_stopped_gateway_is_refused(setup):
    setup.openclaw_url = f"http://127.0.0.1:{free_port()}"
    (found,) = problems(setup, "gateway")
    assert "does not answer" in found.detail
    assert found.fix.startswith("openclaw --profile argus gateway --port 18789")


def test_a_missing_gateway_token_is_refused_without_printing_it(setup):
    setup.gateway_token.write_text("")
    out = io.StringIO()
    found = [p for p in pre.run_checks(setup, out=out) if p.check == "gateway"]
    assert len(found) == 1 and "no OpenClaw gateway token" in found[0].detail
    assert "bash config/openclaw/setup.sh" in found[0].fix


def test_the_token_is_never_printed(setup):
    out = io.StringIO()
    pre.run_checks(setup, out=out)
    assert "secret-token" not in out.getvalue()


def test_busy_ports_are_refused(setup):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", setup.ports[0]))
        listener.listen()
        (found,) = problems(setup, "ports")
    assert f"port {setup.ports[0]} is in use" in found.detail
    assert f"ss -ltnp 'sport = :{setup.ports[0]}'" in found.fix


def test_another_heavy_job_is_refused(setup):
    setup.processes = [
        (4242, "/home/u/argus-deps/PX4-Autopilot/build/px4_sitl_default/bin/px4 -d -w x"),
        (4343, "gz sim -g --render-engine-gui plugin.so"),
        (4444, "/usr/bin/python3 -m http.server"),
    ]
    found = problems(setup, "heavy jobs")
    assert [p.detail.split(":")[0] for p in found] == ["PX4 SITL is running", "Gazebo is running"]
    assert "kill 4242" in found[0].fix


def test_a_held_heavy_lock_is_refused_unless_this_session_holds_it(setup):
    holder = subprocess.Popen(["flock", str(setup.heavy_lock), "sleep", "30"])
    try:
        for _ in range(100):
            if setup.heavy_lock.exists() and problems(setup, "heavy jobs"):
                break
            threading.Event().wait(0.05)
        (found,) = problems(setup, "heavy jobs")
        assert "holds the machine's lock" in found.detail
        setup.own_fds = [str(setup.heavy_lock)]  # inherited from the launcher's own flock
        assert problems(setup, "heavy jobs") == []
    finally:
        holder.kill()
        holder.wait()


def test_the_loopback_only_namespace_is_refused(setup):
    setup.interfaces = ["lo"]
    (found,) = problems(setup, "network")
    assert "OpenClaw needs the internet" in found.detail


def test_a_full_disk_is_refused(setup):
    setup.min_free_gb = 10**9
    (found,) = problems(setup, "disk")
    assert "GB free" in found.detail


def test_a_missing_simulator_build_is_refused(setup):
    (setup.deps / "PX4-Autopilot/build/px4_sitl_default/bin/px4").unlink()
    (found,) = problems(setup, "simulator")
    assert "Simulator stack" in found.fix


def test_the_command_line_refuses_and_writes_the_resolved_paths(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ARGUS_DATA", str(tmp_path / "nothing"))
    monkeypatch.setenv("ARGUS_ORB_NODE", str(tmp_path / "node"))
    monkeypatch.setattr(pre, "CHECKS", (("scene", pre.check_scene),))
    env = tmp_path / "session.env"
    assert pre.main(["--scene", "flood-dev-a/baseline", "--env-out", str(env)]) == 1
    out = capsys.readouterr().out
    assert "FAIL  scene" in out and "preflight: 1 problem(s)" in out
    values = dict(line.split("=", 1) for line in env.read_text().splitlines())
    assert values["ARGUS_ORB_NODE"] == str(tmp_path / "node")
    assert values["M2_SCENE_DIR"] == str(tmp_path / "nothing/scenes/flood-dev-a/baseline")
    assert values["M2_SLAM"] == "none"  # no SLAM is the default (#190)
    assert os.environ["ARGUS_DATA"] == str(tmp_path / "nothing")


# ---------------------------------------------------------------- no SLAM (#190)


def test_with_no_slam_the_orbslam3_build_is_not_checked(setup):
    setup.slam = "none"
    setup.orb_node.unlink()
    shutil.rmtree(setup.slam_install)
    out = io.StringIO()
    assert pre.run_checks(setup, out=out) == []
    assert "skip  orb-slam3: no SLAM in this run" in out.getvalue()
    assert out.getvalue().count("ok    ") == len(pre.CHECKS) - 1
    setup.slam = "orbslam3"
    assert problems(setup, "orb-slam3")  # selected again, the missing build is refused


def test_the_command_line_defaults_to_no_slam_and_writes_the_choice(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ARGUS_DATA", str(tmp_path / "nothing"))
    monkeypatch.setattr(pre, "CHECKS", (("orb-slam3", pre.check_orbslam3),))
    env = tmp_path / "session.env"
    assert pre.main(["--env-out", str(env)]) == 0
    assert "SLAM none" in capsys.readouterr().out
    monkeypatch.setenv("ARGUS_DEPS", str(tmp_path / "no-deps"))
    assert pre.main(["--slam", "orbslam3", "--env-out", str(env)]) == 1
    assert "FAIL  orb-slam3" in capsys.readouterr().out
    values = dict(line.split("=", 1) for line in env.read_text().splitlines())
    assert values["M2_SLAM"] == "orbslam3"
