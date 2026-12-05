#!/usr/bin/env python3
"""M2-RES01 (#85) machine inventory for a SITL run. Standard library only.

    python3 simulation/scripts/machine_inventory.py --out <run>/machine.json

Records what the measurements ran on:
- the Linux view: CPU model, visible processors, memory, swap and kernel;
- under WSL2, the limits in Windows' .wslconfig and the host's own processors and memory;
- the NVIDIA GPU (nvidia-smi) and the rendering selection (gpu_render_env.sh);
- whether the laptop ran on mains power, and the other heavy Windows applications open at the time
  (over 300 MB), because the owner agreed that measurement runs record them. This only reads; it never changes a setting.
"""

import argparse
import configparser
import json
import os
import platform
import subprocess
from pathlib import Path

HEAVY_MB = 300


def run(cmd: list[str], timeout: float = 15) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def cpu_model() -> str | None:
    try:
        text = Path("/proc/cpuinfo").read_text()
    except OSError:  # no /proc, e.g. a macOS host
        return None
    for line in text.splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return None


def meminfo_mb(key: str) -> int | None:
    try:
        text = Path("/proc/meminfo").read_text()
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith(key + ":"):
            return int(line.split()[1]) // 1024
    return None


def is_wsl() -> bool:
    return "microsoft" in platform.release().lower()


def in_container() -> bool:
    """A Docker/OCI container. On WSL2 it shares the WSL kernel, so is_wsl() alone would
    report a container run as a native WSL measurement."""

    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        return True
    try:
        return any(
            marker in Path("/proc/1/cgroup").read_text() for marker in ("docker", "containerd")
        )
    except OSError:
        return False


def parse_wslconfig(text: str) -> dict:
    """The [wsl2] settings. Windows tolerates repeated keys (the last wins) and stray lines;
    a file this parser still cannot read is recorded as such instead of losing machine.json."""

    parser = configparser.ConfigParser(strict=False)
    try:
        parser.read_string(text)
    except configparser.Error as error:
        return {"unparsed": type(error).__name__}
    return dict(parser["wsl2"]) if parser.has_section("wsl2") else {}


AC_BATTERY_STATUSES = {2, 3, 6, 7, 8, 9, 11}
"""Win32_Battery.BatteryStatus values that mean external power: 2 on AC, 3 fully charged,
6-9 charging, 11 partially charged (not discharging). 1, 4 and 5 are discharging."""


def mains_power(power_online: list, battery_statuses: list) -> bool | None:
    """Windows' own AC-line flag (root/wmi BatteryStatus.PowerOnline) when present; otherwise
    the Win32_Battery codes. No battery at all means a mains-powered machine."""

    flags = [bool(v) for v in power_online if v is not None]
    if flags:
        return any(flags)
    codes = [int(v) for v in battery_statuses if v is not None]
    if not codes:
        return True
    return all(code in AC_BATTERY_STATUSES for code in codes)


def wslconfig() -> dict | None:
    profile = run(["cmd.exe", "/c", "echo %USERPROFILE%"]).strip()
    if not profile:
        return None
    path = Path(run(["wslpath", "-u", profile]).strip()) / ".wslconfig"
    if not path.is_file():
        return {"path": str(path), "present": False}
    return {"path": str(path), "present": True, "wsl2": parse_wslconfig(path.read_text())}


def windows_host() -> dict | None:
    script = (
        "$cs=Get-CimInstance Win32_ComputerSystem;"
        "$p=Get-CimInstance Win32_Processor;"
        "[pscustomobject]@{"
        "memory_gb=[math]::Round($cs.TotalPhysicalMemory/1GB,1);"
        "logical_processors=($p|Measure-Object NumberOfLogicalProcessors -Sum).Sum;"
        "gpus=@(Get-CimInstance Win32_VideoController|ForEach-Object Name);"
        "power_online=@(Get-CimInstance -Namespace root/wmi -ClassName BatteryStatus"
        " -ErrorAction SilentlyContinue|ForEach-Object PowerOnline);"
        "battery_statuses=@(Get-CimInstance Win32_Battery|ForEach-Object BatteryStatus);"
        f"heavy_apps=@(Get-Process|Where-Object {{$_.WorkingSet64 -gt {HEAVY_MB}MB}}|"
        "Sort-Object WorkingSet64 -Descending|"
        "ForEach-Object {[pscustomobject]@{name=$_.ProcessName;"
        "mb=[math]::Round($_.WorkingSet64/1MB)}})"
        "}|ConvertTo-Json -Depth 3 -Compress"
    )
    out = run(["powershell.exe", "-NoProfile", "-Command", script], timeout=30).strip()
    try:
        host = json.loads(out) if out else None
    except json.JSONDecodeError:
        return None
    if isinstance(host, dict):
        host["on_mains_power"] = mains_power(
            host.pop("power_online", None) or [], host.pop("battery_statuses", None) or []
        )
    return host


def nvidia() -> dict | None:
    out = run(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,driver_version",
            "--format=csv,noheader,nounits",
        ]
    ).strip()
    parts = [p.strip() for p in out.splitlines()[0].split(",")] if out else []
    if len(parts) != 3:
        return None
    return {"name": parts[0], "memory_total_mb": float(parts[1]), "driver": parts[2]}


def inventory() -> dict:
    container = in_container()
    # Inside a container (even on the WSL2 kernel) Windows is not reachable: skip its probes.
    on_windows = is_wsl() and not container
    return {
        "linux": {
            "cpu_model": cpu_model(),
            "visible_processors": os.cpu_count(),
            "memory_total_mb": meminfo_mb("MemTotal"),
            "swap_total_mb": meminfo_mb("SwapTotal"),
            "kernel": platform.release(),
            "wsl": is_wsl(),
            "container": container,
        },
        "wslconfig": wslconfig() if on_windows else None,
        "windows_host": windows_host() if on_windows else None,
        "nvidia": nvidia(),
        "rendering": {
            key: os.environ.get(key)
            for key in (
                "ARGUS_RENDER_ADAPTER",
                "GALLIUM_DRIVER",
                "MESA_D3D12_DEFAULT_ADAPTER_NAME",
                "LIBGL_ALWAYS_SOFTWARE",
                "ARGUS_GZ_RENDER_PLUGIN",
            )
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = inventory()
    args.out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
