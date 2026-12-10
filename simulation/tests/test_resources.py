"""M2-RES01 (#85): the resource sampler's and machine inventory's pure functions."""

import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sampler = load("resource_sampler")
inventory = load("machine_inventory")


@pytest.mark.parametrize(
    ("cmdline", "component"),
    [
        (
            "/home/u/argus-deps/PX4-Autopilot/build/px4_sitl_default/bin/px4 -d -w /run/px4-rootfs /etc",
            "px4",
        ),
        ("gz sim --verbose=1 -r -s /home/u/ARGUS/simulation/worlds/argus_flood.sdf", "gz-server"),
        (
            "gz sim -g --render-engine-gui /usr/lib/x86_64-linux-gnu/gz-rendering-8/engine-plugins/x.so",
            "gz-gui",
        ),
        ("/home/u/argus-deps/xrce-install/bin/MicroXRCEAgent udp4 -p 8888", "xrce-agent"),
        (
            "/opt/ros/jazzy/lib/ros_gz_bridge/parameter_bridge --ros-args -p config_file:=x.yaml",
            "clock-bridge",
        ),
        (
            "/opt/ros/jazzy/lib/ros_gz_bridge/parameter_bridge --ros-args "
            "-p config_file:=/r/simulation/configs/gz_bridge_stereo.yaml",
            "stereo-bridge",
        ),
        (
            "/usr/bin/python3 /opt/ros/jazzy/bin/ros2 bag record -s mcap -o bag /clock",
            "bag-recorder",
        ),
        (
            "/usr/bin/python3 /ws/install/argus_executor/lib/argus_executor/executor --ros-args",
            "executor",
        ),
        (
            "/home/u/ARGUS/.venv/bin/python /home/u/ARGUS/.venv/bin/uvicorn argus_backend.app:create_app",
            "backend",
        ),
        ("openclaw-gateway", "openclaw"),
        ("node /home/u/ARGUS/apps/dashboard/node_modules/.bin/vite --host 127.0.0.1", "dashboard"),
        (
            "/home/u/.cache/ms-playwright/chromium_headless_shell-1248/chrome-linux/headless_shell",
            "browser",
        ),
        ("python3 simulation/scripts/resource_sampler.py --run data/runs/x", "sampler"),
        (
            "/home/u/ARGUS/.venv/bin/python3 /home/u/ARGUS/.venv/bin/argus-detect live --out x",
            "person-detector",
        ),
        (
            "/home/u/ARGUS/.venv/bin/python3 /home/u/ARGUS/.venv/bin/argus-vlm live --out x",
            "vlm-worker",
        ),
        (
            "/home/u/ARGUS/.venv/bin/python3 /home/u/ARGUS/.venv/bin/argus-depth live --out x",
            "stereo-depth",
        ),
        (
            "python3 /home/u/ARGUS/simulation/scripts/executor_scenario.py --scenario happy",
            "scenario",
        ),
        ("/usr/bin/bash -l", None),
    ],
)
def test_processes_are_grouped_into_components(cmdline, component):
    assert sampler.classify(cmdline) == component


def test_nvidia_smi_and_px4_listener_output_parse():
    assert sampler.parse_nvidia("NVIDIA GeForce RTX 3050 Laptop GPU, 37, 1210, 4096\n") == {
        "name": "NVIDIA GeForce RTX 3050 Laptop GPU",
        "util_pct": 37.0,
        "mem_used_mb": 1210.0,
        "mem_total_mb": 4096.0,
    }
    assert sampler.parse_nvidia("") is None
    assert sampler.parse_nvidia("NVIDIA, [N/A], 1, 2") is None
    listener = "TOPIC: battery_status\n    timestamp: 1052124000 (352.231995 seconds ago)\n"
    assert sampler.parse_listener_age(listener) == pytest.approx(352.231995)
    assert sampler.parse_listener_age("never published") is None


def row(wall, cpu=10.0, rtf=1.0, stale=False, gpu_mem=500.0):
    return {
        "wall": wall,
        "components": {"px4": {"cpu_pct": cpu, "rss_mb": 300.0, "procs": 1}},
        "system": {"cpus": 8, "cpu_busy_pct": 50.0, "mem_available_mb": 4000, "swap_used_mb": 0},
        "gpu": {"name": "RTX", "util_pct": 20.0, "mem_used_mb": gpu_mem, "mem_total_mb": 4096.0},
        "sim": {"world": "argus_flood", "real_time_factor": rtf},
        "px4": {"battery_age_s": 9.0 if stale else 0.1, "battery_stale": stale},
    }


def test_the_summary_reports_peaks_and_the_px4_stall():
    rows = [row(0, cpu=10), row(1, cpu=30, rtf=0.5), row(2, cpu=20, stale=True, gpu_mem=900)]
    summary = sampler.summarize(rows)
    assert summary["samples"] == 3 and summary["duration_s"] == 2
    assert summary["components"]["px4"]["cpu_pct"] == {"mean": 20.0, "p95": 30.0, "max": 30.0}
    assert summary["gpu"]["mem_used_mb_max"] == 900.0
    assert summary["real_time_factor"]["min"] == 0.5
    assert summary["px4_battery_stale"] == {"samples": 1, "first_wall": 2}
    text = sampler.markdown(summary)
    assert "| px4 | 20.0 | 30.0 | 30.0 | 300.0 |" in text
    assert "stale (> 5 s): 1 samples" in text


def test_an_empty_or_gpu_less_run_still_summarizes():
    no_gpu = row(0)
    no_gpu["gpu"] = None
    no_gpu["sim"]["real_time_factor"] = None
    summary = sampler.summarize([no_gpu])
    assert summary["gpu"]["name"] is None and summary["real_time_factor"]["mean"] is None
    assert sampler.summarize([])["samples"] == 0


def test_wslconfig_limits_parse():
    text = "[wsl2]\nmemory=8GB\nprocessors=8\nswap=8GB\nnetworkingMode=mirrored\n"
    assert inventory.parse_wslconfig(text) == {
        "memory": "8GB",
        "processors": "8",
        "swap": "8GB",
        "networkingmode": "mirrored",
    }
    assert inventory.parse_wslconfig("[other]\nx=1\n") == {}


def test_a_cut_off_last_line_still_summarizes(tmp_path):
    import json

    lines = [json.dumps(row(0, cpu=10)), json.dumps(row(1, cpu=30))]
    (tmp_path / "resources.jsonl").write_text(
        "\n".join(lines) + "\n" + json.dumps(row(2))[:40], encoding="utf-8"
    )
    rows, skipped = sampler.read_rows(tmp_path / "resources.jsonl")
    assert len(rows) == 2 and skipped == 1
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "resource_sampler.py"), "--summarize", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    summary = json.loads((tmp_path / "resources-summary.json").read_text())
    assert summary["samples"] == 2 and summary["skipped_lines"] == 1
    assert "Skipped 1 incomplete line" in result.stdout


@pytest.mark.parametrize(
    ("power_online", "statuses", "expected"),
    [
        ([True], [1], True),  # Windows' own AC flag wins
        ([False], [2], False),
        ([], [2], True),  # on AC
        ([], [3], True),  # fully charged on AC
        ([], [6], True),  # charging
        ([], [1], False),  # discharging
        ([], [4], False),  # low, discharging
        ([], [], True),  # no battery: a mains-powered machine
    ],
)
def test_mains_power_is_read_correctly_while_charging(power_online, statuses, expected):
    assert inventory.mains_power(power_online, statuses) is expected


def test_a_malformed_wslconfig_does_not_lose_the_inventory():
    # Windows accepts a repeated key (the last wins).
    assert inventory.parse_wslconfig("[wsl2]\nmemory=6GB\nmemory=8GB\n")["memory"] == "8GB"
    assert inventory.parse_wslconfig("memory=8GB\n[wsl2]\nprocessors=8\n") == {
        "unparsed": "MissingSectionHeaderError"
    }


def test_a_container_on_the_wsl_kernel_skips_the_windows_probes(monkeypatch):
    monkeypatch.setattr(inventory, "is_wsl", lambda: True)
    monkeypatch.setattr(inventory, "in_container", lambda: True)
    monkeypatch.setattr(inventory, "nvidia", lambda: None)

    def windows_probe(*_args, **_kwargs):
        raise AssertionError("Windows probed from inside a container")

    monkeypatch.setattr(inventory, "wslconfig", windows_probe)
    monkeypatch.setattr(inventory, "windows_host", windows_probe)
    data = inventory.inventory()
    assert data["linux"]["wsl"] is True and data["linux"]["container"] is True
    assert data["wslconfig"] is None and data["windows_host"] is None


def test_a_host_without_proc_records_unknowns_instead_of_failing(monkeypatch):
    real_read_text = Path.read_text

    def read_text(path, *args, **kwargs):
        if str(path).startswith("/proc/"):
            raise FileNotFoundError(path)
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(inventory, "is_wsl", lambda: False)
    monkeypatch.setattr(inventory, "nvidia", lambda: None)
    linux = inventory.inventory()["linux"]
    assert linux["cpu_model"] is None
    assert linux["memory_total_mb"] is None and linux["swap_total_mb"] is None


def test_proc_cpu_and_memory_are_parsed(monkeypatch):
    files = {
        "/proc/cpuinfo": "processor\t: 0\nmodel name\t: Test CPU\n",
        "/proc/meminfo": "MemTotal:        2048 kB\nSwapTotal:       0 kB\n",
    }
    monkeypatch.setattr(Path, "read_text", lambda path, *a, **k: files[str(path)])
    assert inventory.cpu_model() == "Test CPU"
    assert inventory.meminfo_mb("MemTotal") == 2
    assert inventory.meminfo_mb("Missing") is None
