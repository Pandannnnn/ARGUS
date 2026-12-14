#!/usr/bin/env python3
"""DOC-M2RUN01 (#164): check this machine before an M2 run in simulation.

    python3 simulation/scripts/m2_preflight.py [--scene flood-dev-a/baseline] [--slam orbslam3]
                                               [--env-out FILE]

Each check prints `ok` or `FAIL` with what is wrong and the command that fixes it. The exit
status is 0 only when every check passes; `m2_run.sh up` (the launcher) refuses to continue
otherwise. Four of the checks come from the owner's drifted checkout of 2026-12-11 (#164):
an installed executor older than its source, a scene generated without the Harmonic render
plugin, and a missing model extra and Fuel cache.

The run has no SLAM by default (#190): the ORB-SLAM3 build is then not checked. `--slam
orbslam3` checks it too, for a run with ORB-SLAM3.

Paths follow the run's own variables, so the launcher, the stack and the ORB-SLAM3 terminal
check and use the same builds: ARGUS_DATA (default <checkout>/data), ARGUS_ROS_INSTALL,
ARGUS_DEPS, ARGUS_ORB_NODE, ARGUS_SLAM_INSTALL, ARGUS_VLM_WEIGHTS, ARGUS_DETECTOR_WEIGHTS,
ARGUS_OPENCLAW_URL and ARGUS_HEAVY_LOCK. `--env-out` writes the resolved values for the
launcher's session file. Standard library only; it starts nothing and changes nothing.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCENE = "flood-dev-a/baseline"
SLAM_CHOICES = ("none", "orbslam3")
"""No SLAM (the default, #190) or ORB-SLAM3 beside the stack."""
STANDIN_SETTINGS = "config/vlm/annotation-live-standin-v1.json"
DETECTOR_CONFIG = "config/detection/rtdetr-r18vd-pilot-v2.json"
PORTS = (8000, 5173)
"""The backend and the dashboard (Vite proxies /api to 8000)."""
MIN_FREE_GB = 6
"""qa01's bound: a recording and its run folder need a few GB, and WSL2 grows into C:."""
HARMONIC_PLUGIN_GLOB = "/usr/lib/*/gz-rendering-8/engine-plugins/libgz-rendering8-ogre2.so"
GATEWAY_TOKEN = Path.home() / ".openclaw-argus" / "argus-gateway.token"
EXECUTOR_PACKAGES = ("argus_executor", "argus_bringup")
NODE_SOURCE = "experiments/slam/orbslam3/ros2_ws/src"
HEAVY = (
    ("PX4 SITL", r"(^|/)px4( |$)"),
    ("Gazebo", r"(^|[ /])gz sim( |$)"),
    ("the XRCE agent", r"(^|/)MicroXRCEAgent( |$)"),
    ("a build", r"(^|/)(colcon|cmake|cc1plus)( |$)"),
    ("ORB-SLAM3", r"orbslam3_adapter|history_probe|run_adapter\.sh|run_replay\.sh"),
    ("VINS-Fusion", r"vins_node|vins_fusion|loop_fusion"),
    ("the detector", r"(^|/)argus-detect( |$)"),
    ("depth", r"(^|/)argus-depth( |$)"),
    ("the VLM worker", r"(^|/)argus-vlm( |$)"),
    ("a raw recording or replay", r"raw_replay\.py"),
)
"""What `ps` shows for a job that needs the 8 GB machine to itself (qa01's list, plus kin)."""


@dataclass(frozen=True)
class Problem:
    check: str
    detail: str
    fix: str


@dataclass
class Setup:
    """Everything the checks read. `from_environment` fills it; tests build their own."""

    root: Path
    data: Path
    scene_id: str
    variant: str
    ros_install: Path
    deps: Path
    orb_node: Path
    slam_install: Path
    vlm_weights: Path
    detector_weights: Path
    python: Path
    openclaw_url: str
    gateway_token: Path
    heavy_lock: Path
    harmonic_plugins: list[str] = field(default_factory=list)
    ros_setup: Path = Path("/opt/ros/jazzy/setup.bash")
    ports: tuple[int, ...] = PORTS
    disk_paths: tuple[Path, ...] = ()
    min_free_gb: float = MIN_FREE_GB
    interfaces: list[str] | None = None
    """Network interfaces; None reads /sys/class/net."""
    processes: list[tuple[int, str]] | None = None
    """(pid, command line) of other processes; None reads /proc."""
    own_fds: list[str] | None = None
    """Paths this process holds open; None reads /proc/self/fd."""
    node_source_epoch: float | None = None
    """Last commit time of the ORB-SLAM3 node's source; None asks git."""
    model_probe: Callable[[Path], int] | None = None
    """Runs the model-extra probe; returns 0 ok, 3 no CUDA, other = no extra."""
    slam: str = "none"
    """``none`` (no SLAM, #190) or ``orbslam3``: only then is the ORB-SLAM3 build checked."""

    @property
    def scene_dir(self) -> Path:
        return self.data / "scenes" / self.scene_id / self.variant

    @property
    def fuel(self) -> Path:
        return self.data / "fuel"

    @classmethod
    def from_environment(cls, scene: str, root: Path = ROOT, slam: str = "none") -> Setup:
        scene_id, _, variant = scene.partition("/")
        env = os.environ.get
        home = Path.home()
        deps = Path(env("ARGUS_DEPS") or home / "argus-deps")
        data = Path(env("ARGUS_DATA") or root / "data")
        orb = deps / "orbslam3"
        disks = [data]
        if Path("/mnt/c").is_dir():  # WSL2's disk image grows into C:
            disks.append(Path("/mnt/c"))
        return cls(
            root=root,
            data=data,
            scene_id=scene_id,
            variant=variant or "baseline",
            ros_install=Path(env("ARGUS_ROS_INSTALL") or root / "runtime/ros2_ws/install"),
            deps=deps,
            orb_node=Path(
                env("ARGUS_ORB_NODE")
                or orb
                / "node_ws/install/argus_orbslam3_probe/lib/argus_orbslam3_probe"
                / "history_probe"
            ),
            slam_install=Path(env("ARGUS_SLAM_INSTALL") or orb / "argus_install"),
            vlm_weights=Path(
                env("ARGUS_VLM_WEIGHTS") or pinned_weights(root, vlm_model_config(root), home)
            ),
            detector_weights=Path(
                env("ARGUS_DETECTOR_WEIGHTS") or pinned_weights(root, root / DETECTOR_CONFIG, home)
            ),
            python=root / ".venv/bin/python",
            openclaw_url=env("ARGUS_OPENCLAW_URL") or "http://127.0.0.1:18789",
            gateway_token=GATEWAY_TOKEN,
            heavy_lock=Path(
                env("ARGUS_HEAVY_LOCK") or home / ".local/share/argus-watch/heavy.lock"
            ),
            harmonic_plugins=sorted(str(p) for p in Path("/").glob(HARMONIC_PLUGIN_GLOB[1:])),
            disk_paths=tuple(disks),
            slam=slam,
        )

    def resolved_env(self) -> dict[str, str]:
        """The values every terminal of a session must share (the launcher's session file)."""

        return {
            "ARGUS_DATA": str(self.data),
            "ARGUS_ROS_INSTALL": str(self.ros_install),
            "ARGUS_DEPS": str(self.deps),
            "ARGUS_ORB_NODE": str(self.orb_node),
            "ARGUS_SLAM_INSTALL": str(self.slam_install),
            "ARGUS_VLM_WEIGHTS": str(self.vlm_weights),
            "ARGUS_DETECTOR_WEIGHTS": str(self.detector_weights),
            "ARGUS_OPENCLAW_URL": self.openclaw_url,
            "M2_SCENE_ID": self.scene_id,
            "M2_VARIANT": self.variant,
            "M2_SCENE_DIR": str(self.scene_dir),
            "M2_SLAM": self.slam,
        }


def vlm_model_config(root: Path) -> Path:
    settings = json.loads((root / STANDIN_SETTINGS).read_text())
    return root / "config/vlm" / settings["model_config_file"]


def pinned_weights(root: Path, config: Path, home: Path) -> Path:
    """The CLIs' default: ~/argus-deps/models/<owner>--<repo>/<revision>."""

    model = json.loads(config.read_text())["model"]
    return home / "argus-deps/models" / model["repo_id"].replace("/", "--") / model["revision"]


def rel(setup: Setup, path: Path) -> str:
    try:
        return str(path.relative_to(setup.root))
    except ValueError:
        return str(path)


# ---------------------------------------------------------------- checks


def check_checkout(setup: Setup) -> list[Problem]:
    problems = []
    if not setup.python.exists():
        problems.append(
            Problem("checkout", f"no {rel(setup, setup.python)}", "uv sync --frozen --all-packages")
        )
    vite = setup.root / "apps/dashboard/node_modules/.bin/vite"
    if not vite.exists():
        problems.append(
            Problem("checkout", f"no {rel(setup, vite)}", "npm --prefix apps/dashboard ci")
        )
    return problems


def run_model_probe(python: Path) -> int:
    code = "import sys, torch, transformers\nsys.exit(0 if torch.cuda.is_available() else 3)\n"
    try:
        return subprocess.run(
            [str(python), "-c", code], capture_output=True, timeout=180, check=False
        ).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 1


def check_model_extra(setup: Setup) -> list[Problem]:
    if not setup.python.exists():
        return []  # reported by the checkout check
    status = (setup.model_probe or run_model_probe)(setup.python)
    if status == 0:
        return []
    if status == 3:
        return [
            Problem(
                "model extra",
                "torch is installed but sees no CUDA GPU (the detector and the VLM run on cuda)",
                "check `nvidia-smi` and the NVIDIA driver for WSL2, then run this again",
            )
        ]
    return [
        Problem(
            "model extra",
            "torch/transformers are not importable from .venv (a plain `uv sync` removes them)",
            "uv sync --frozen --all-packages --extra model",
        )
    ]


def check_simulator(setup: Setup) -> list[Problem]:
    needed = [
        setup.ros_setup,
        setup.deps / "PX4-Autopilot/build/px4_sitl_default/bin/px4",
        setup.deps / "xrce-install/bin/MicroXRCEAgent",
        setup.deps / "ws_px4/install/setup.bash",
    ]
    return [
        Problem(
            "simulator",
            f"missing {path}",
            "the M1 one-time setup, step 2 (README, 'Simulator stack')",
        )
        for path in needed
        if not path.exists()
    ]


def package_drift(source: Path, install: Path, package: str) -> list[str]:
    """Files of a colcon-installed ament_python package that differ from the checkout's source.

    Compares the package's Python modules and launch files; a --symlink-install points back at
    the source and always matches. An empty list means the installed package is the source's.
    """

    sites = sorted((install / package / "lib").glob(f"python3*/site-packages/{package}"))
    if not sites:
        return [f"{package} is not installed in {install}"]
    site = sites[0]
    pairs = []
    module = source / package
    for path in sorted(module.rglob("*.py")):
        pairs.append((path, site / path.relative_to(module)))
    for path in sorted(site.rglob("*.py")):
        if not (module / path.relative_to(site)).exists():
            pairs.append((module / path.relative_to(site), path))
    launch = source / "launch"
    if launch.is_dir():
        for path in sorted(launch.iterdir()):
            if path.is_file():
                pairs.append((path, install / package / "share" / package / "launch" / path.name))
    drift = []
    for src, inst in pairs:
        if not src.exists():
            drift.append(f"{package}: {inst.name} is installed but no longer in the source")
        elif not inst.exists():
            drift.append(f"{package}: {src.relative_to(source)} is not installed")
        elif src.read_bytes() != inst.read_bytes():
            drift.append(f"{package}: {src.relative_to(source)} differs from the installed copy")
    return drift


def check_executor_install(setup: Setup) -> list[Problem]:
    fix = (
        "(cd runtime/ros2_ws && source /opt/ros/jazzy/setup.bash && "
        "source ~/argus-deps/ws_px4/install/setup.bash && "
        "colcon build --packages-select argus_bringup argus_executor)"
        "   # or point ARGUS_ROS_INSTALL at an install built from this checkout"
    )
    if not (setup.ros_install / "setup.bash").exists():
        return [Problem("executor install", f"no {setup.ros_install}/setup.bash", fix)]
    drift = []
    for package in EXECUTOR_PACKAGES:
        drift += package_drift(
            setup.root / "runtime/ros2_ws/src" / package, setup.ros_install, package
        )
    if not drift:
        return []
    shown = "; ".join(drift[:3]) + (f"; and {len(drift) - 3} more" if len(drift) > 3 else "")
    return [
        Problem(
            "executor install",
            f"the installed executor does not match this checkout's source ({shown})",
            fix,
        )
    ]


def sensors_render_engines(sdf: Path) -> list[str]:
    root = ET.parse(sdf).getroot()
    return [
        (plugin.findtext("render_engine") or "").strip()
        for plugin in root.iter("plugin")
        if plugin.get("name") == "gz::sim::systems::Sensors"
    ]


def sha256_text(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()


def check_scene(setup: Setup) -> list[Problem]:
    config = setup.root / "simulation/scenes" / f"{setup.scene_id}.json"
    out = ""
    if setup.data != setup.root / "data":
        out = f" --out {setup.data}/scenes --truth-out {setup.data}/evaluation/scenes"
    generate = (
        "(source simulation/scripts/gz_harmonic_env.sh && source simulation/scripts/gpu_render_env.sh"
        " && python3 simulation/scripts/generate_flood_scene.py"
        f" simulation/scenes/{setup.scene_id}.json{out})"
    )
    if not config.exists():
        return [
            Problem(
                "scene",
                f"no scene config {rel(setup, config)}",
                "choose a scene in simulation/scenes/",
            )
        ]
    if "eval" in setup.scene_id:
        return [
            Problem(
                "scene",
                f"{setup.scene_id} is the sealed evaluation layout",
                "use a development scene",
            )
        ]
    world = f"{setup.scene_id.replace('-', '_')}_{setup.variant}"
    sdf = setup.scene_dir / f"{world}.sdf"
    manifest_path = setup.scene_dir / "manifest.json"
    if not sdf.exists() or not manifest_path.exists():
        return [
            Problem(
                "scene", f"{rel(setup, setup.scene_dir)} has no {sdf.name} and manifest", generate
            )
        ]
    problems = []
    if not setup.harmonic_plugins:
        problems.append(
            Problem(
                "scene",
                "no Gazebo Harmonic OGRE2 render plugin (gz-rendering-8) on this machine",
                "bash simulation/scripts/setup_sitl_host.sh",
            )
        )
    try:
        engines = sensors_render_engines(sdf)
    except ET.ParseError as error:
        return [Problem("scene", f"{sdf.name} is not valid SDF ({error})", generate)]
    if setup.harmonic_plugins and not any(e in setup.harmonic_plugins for e in engines):
        named = ", ".join(repr(e) for e in engines) or "no render engine"
        problems.append(
            Problem(
                "scene",
                f"{sdf.name} names {named}, not the Harmonic render plugin "
                f"{setup.harmonic_plugins[0]} (the camera sensors crash: 'Found no render engine "
                "plugins'); it was generated without the Harmonic environment",
                generate,
            )
        )
    manifest = json.loads(manifest_path.read_text())
    stale = []
    if manifest.get("config_sha256") != sha256_text(config):
        stale.append("its scene config changed")
    if manifest.get("assets_sha256") != sha256_text(setup.root / "simulation/scenes/assets.json"):
        stale.append("the asset pins changed")
    if (
        manifest.get("generator_version")
        != load_script(
            setup.root, "generate_flood_scene", "simulation/scripts/generate_flood_scene.py"
        ).GENERATOR_VERSION
    ):
        stale.append("the generator changed")
    if manifest.get("inspection_view"):
        stale.append(
            f"it was generated --inspect {manifest['inspection_view']} (an inspection camera)"
        )
    if stale:
        problems.append(
            Problem(
                "scene",
                f"{rel(setup, setup.scene_dir)} is out of date: " + ", ".join(stale),
                generate,
            )
        )
    if not list((setup.scene_dir / "zones").glob("*.json")):
        problems.append(
            Problem("scene", f"{rel(setup, setup.scene_dir)}/zones has no zone entry", generate)
        )
    return problems


def load_script(root: Path, name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, root / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up while the class is built
    spec.loader.exec_module(module)
    return module


def check_people_models(setup: Setup) -> list[Problem]:
    assets = json.loads((setup.root / "simulation/scenes/assets.json").read_text())["people"]
    fix = (
        "(source simulation/scripts/gz_harmonic_env.sh && python3 docker/cache-scene-assets.py "
        f"--assets simulation/scenes/assets.json --cache-dir {rel(setup, setup.fuel)})"
    )
    cache = load_script(setup.root, "cache_scene_assets", "docker/cache-scene-assets.py")
    problems = []
    for key, asset in assets.items():
        directory = cache.model_directory(setup.fuel, asset["uri"])
        missing = [f for f in ("model.config", "model.sdf") if not (directory / f).is_file()]
        if missing:
            problems.append(
                Problem(
                    "people models",
                    f"{key}: no {', '.join(missing)} in {rel(setup, directory)}",
                    fix,
                )
            )
            continue
        excluded = asset.get("excluded_includes") or []
        sdf = (directory / "model.sdf").read_text(errors="replace")
        if excluded and (
            not (directory / "argus-source.json").is_file() or any(uri in sdf for uri in excluded)
        ):
            problems.append(
                Problem(
                    "people models",
                    f"{key}: {rel(setup, directory)} is not prepared (its unpinned include is still there)",
                    fix,
                )
            )
    return problems


def node_source_epoch(root: Path) -> float | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%ct", "--", NODE_SOURCE],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        ).stdout.strip()
        return float(out) if out else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def check_orbslam3(setup: Setup) -> list[Problem]:
    build = (
        "experiments/slam/orbslam3/scripts/build.sh   # about 8 min; or point ARGUS_ORB_NODE and "
        "ARGUS_SLAM_INSTALL at a current build"
    )
    orb = setup.deps / "orbslam3/ORB_SLAM3"
    problems = []
    pins = json.loads((setup.root / "experiments/slam/orbslam3/pins.json").read_text())
    for path in (orb / "lib/libORB_SLAM3.so", orb / "Vocabulary/ORBvoc.txt", setup.orb_node):
        if not path.exists():
            problems.append(Problem("orb-slam3", f"missing {path}", build))
    if (orb / ".git").exists():
        tree = subprocess.run(
            ["git", "-C", str(orb), "rev-parse", "HEAD^{tree}"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if tree != pins["orbslam3"]["patched_tree"]:
            problems.append(
                Problem(
                    "orb-slam3",
                    f"{orb} is at tree {tree or '?'}, not the pinned patched tree",
                    build,
                )
            )
    if setup.orb_node.exists():
        epoch = setup.node_source_epoch
        if epoch is None:
            epoch = node_source_epoch(setup.root)
        if epoch is not None and setup.orb_node.stat().st_mtime < epoch:
            problems.append(
                Problem(
                    "orb-slam3",
                    f"the node {setup.orb_node} was built before the last change to its source "
                    f"({NODE_SOURCE})",
                    build,
                )
            )
    adapter = setup.slam_install / "argus_slam/lib/argus_slam/orbslam3_adapter"
    if not (setup.slam_install / "setup.bash").exists() or not adapter.exists():
        problems.append(
            Problem("orb-slam3", f"no ORB-SLAM3 adapter in {setup.slam_install}", build)
        )
    else:
        drift = package_drift(
            setup.root / "runtime/ros2_ws/src/argus_slam", setup.slam_install, "argus_slam"
        )
        if drift:
            problems.append(
                Problem(
                    "orb-slam3",
                    f"the adapter in {setup.slam_install} does not match this checkout's source "
                    f"({'; '.join(drift[:3])}{'; …' if len(drift) > 3 else ''})",
                    build,
                )
            )
    return problems


def check_weights(check: str, folder: Path, config: Path, variable: str, how: str) -> list[Problem]:
    model = json.loads(config.read_text())["model"]
    missing = [name for name in model["files"] if not (folder / name).is_file()]
    if not missing:
        return []
    detail = (
        f"{folder} does not exist"
        if not folder.exists()
        else f"{folder} lacks {', '.join(missing)}"
    )
    return [
        Problem(
            check,
            f"{model['repo_id']}@{model['revision'][:12]}: {detail}",
            f"download the pinned files ({how}) into that folder, or set {variable} to the folder that has them",
        )
    ]


def check_vlm_weights(setup: Setup) -> list[Problem]:
    return check_weights(
        "vlm weights",
        setup.vlm_weights,
        vlm_model_config(setup.root),
        "ARGUS_VLM_WEIGHTS",
        "docs/evidence/m2-vlm01.md, 'Download'",
    )


def check_detector_weights(setup: Setup) -> list[Problem]:
    return check_weights(
        "detector weights",
        setup.detector_weights,
        setup.root / DETECTOR_CONFIG,
        "ARGUS_DETECTOR_WEIGHTS",
        "docs/evidence/m2-det01.md, 'Pinned checkpoint'",
    )


def check_gateway(setup: Setup) -> list[Problem]:
    problems = []
    if not setup.gateway_token.is_file() or not setup.gateway_token.read_text().strip():
        problems.append(
            Problem(
                "gateway",
                f"no OpenClaw gateway token at {setup.gateway_token}",
                "bash config/openclaw/setup.sh   (the M1 one-time setup, step 3)",
            )
        )
    try:
        urllib.request.urlopen(setup.openclaw_url + "/", timeout=5).close()
    except urllib.error.HTTPError:
        pass  # it answered
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        problems.append(
            Problem(
                "gateway",
                f"the OpenClaw gateway does not answer at {setup.openclaw_url} ({reason})",
                "openclaw --profile argus gateway --port 18789   # in its own terminal, kept running",
            )
        )
    return problems


def check_network(setup: Setup) -> list[Problem]:
    names = setup.interfaces
    if names is None:
        try:
            names = os.listdir("/sys/class/net")
        except OSError:
            names = []
    if any(name != "lo" for name in names):
        return []
    return [
        Problem(
            "network",
            "only the loopback interface is up; OpenClaw needs the internet",
            "run outside the loopback-only namespace",
        )
    ]


def port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as error:
            return error.errno == errno.EADDRINUSE
    return False


def check_ports(setup: Setup) -> list[Problem]:
    return [
        Problem(
            "ports",
            f"port {port} is in use (the {'backend' if port == 8000 else 'dashboard'} needs it)",
            f"stop what listens there: `ss -ltnp 'sport = :{port}'` shows its PID; stop that PID",
        )
        for port in setup.ports
        if port_busy(port)
    ]


def ancestors(pid: int) -> set[int]:
    seen = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return seen


def list_processes() -> list[tuple[int, str]]:
    mine = ancestors(os.getpid())
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) in mine:
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if raw:
            found.append(
                (int(entry.name), raw.replace(b"\0", b" ").decode(errors="replace").strip())
            )
    return found


def held_paths() -> list[str]:
    paths = []
    for fd in Path("/proc/self/fd").iterdir():
        try:
            paths.append(os.readlink(fd))
        except OSError:
            continue
    return paths


def check_heavy_jobs(setup: Setup) -> list[Problem]:
    problems = []
    processes = setup.processes if setup.processes is not None else list_processes()
    for pid, command in processes:
        for label, pattern in HEAVY:
            if re.search(pattern, command):
                problems.append(
                    Problem(
                        "heavy jobs",
                        f"{label} is running: pid {pid}: {command[:120]}",
                        f"wait for it to finish, or stop it by its PID (kill {pid}) if it is yours",
                    )
                )
                break
    lock = setup.heavy_lock
    own = setup.own_fds if setup.own_fds is not None else held_paths()
    if lock.exists() and str(lock) not in own:
        with open(lock, "a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(handle, fcntl.LOCK_UN)
            except BlockingIOError:
                problems.append(
                    Problem(
                        "heavy jobs",
                        f"another heavy job or test run holds the machine's lock {lock}",
                        f"wait until it ends (`flock {lock} true` returns then)",
                    )
                )
    return problems


def check_disk(setup: Setup) -> list[Problem]:
    problems = []
    for path in setup.disk_paths:
        probe = path
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        free_gb = shutil.disk_usage(probe).free / 1e9
        if free_gb < setup.min_free_gb:
            problems.append(
                Problem(
                    "disk",
                    f"{path} has {free_gb:.1f} GB free; a run needs at least {setup.min_free_gb:g} GB",
                    "delete raw recordings no open work needs (data/replay/*/bag, data/runs/*/stack/bag)",
                )
            )
    return problems


CHECKS: tuple[tuple[str, Callable[[Setup], list[Problem]]], ...] = (
    ("checkout", check_checkout),
    ("model extra", check_model_extra),
    ("simulator", check_simulator),
    ("executor install", check_executor_install),
    ("scene", check_scene),
    ("people models", check_people_models),
    ("orb-slam3", check_orbslam3),  # only with --slam orbslam3
    ("vlm weights", check_vlm_weights),
    ("detector weights", check_detector_weights),
    ("gateway", check_gateway),
    ("network", check_network),
    ("ports", check_ports),
    ("heavy jobs", check_heavy_jobs),
    ("disk", check_disk),
)


def run_checks(setup: Setup, out=None, only: Iterable[str] | None = None) -> list[Problem]:
    out = out or sys.stdout
    wanted = set(only) if only else None
    problems: list[Problem] = []
    for name, check in CHECKS:
        if wanted is not None and name not in wanted:
            continue
        if name == "orb-slam3" and setup.slam != "orbslam3":
            print(f"skip  {name}: no SLAM in this run (--slam orbslam3 checks it)", file=out)
            continue
        found = check(setup)
        problems += found
        if not found:
            print(f"ok    {name}", file=out)
        for problem in found:
            print(f"FAIL  {name}: {problem.detail}", file=out)
            print(f"      fix: {problem.fix}", file=out)
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scene", default=DEFAULT_SCENE, help="<scene_id>/<variant>")
    parser.add_argument(
        "--slam",
        choices=SLAM_CHOICES,
        default="none",
        help="no SLAM (the default) or ORB-SLAM3, whose build is then checked too",
    )
    parser.add_argument(
        "--env-out", type=Path, help="write the resolved paths as shell assignments"
    )
    parser.add_argument("--only", action="append", help="run only this check (repeatable)")
    args = parser.parse_args(argv)
    setup = Setup.from_environment(args.scene, slam=args.slam)
    print(
        f"M2 preflight: scene {setup.scene_id}/{setup.variant}, SLAM {setup.slam}, "
        f"checkout {setup.root}"
    )
    problems = run_checks(setup, only=args.only)
    if args.env_out:
        args.env_out.write_text(
            "".join(f"{k}={shlex.quote(v)}\n" for k, v in setup.resolved_env().items())
        )
    if problems:
        print(f"preflight: {len(problems)} problem(s); fix them and run it again")
        return 1
    print("preflight: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
