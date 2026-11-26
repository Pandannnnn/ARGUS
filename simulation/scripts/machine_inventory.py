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
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return None


def meminfo_mb(key: str) -> int | None:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith(key + ":"):
            return int(line.split()[1]) // 1024
    return None


def is_wsl() -> bool:
    return "microsoft" in platform.release().lower()


def parse_wslconfig(text: str) -> dict:
    parser = configparser.ConfigParser()
    parser.read_string(text)
    return dict(parser["wsl2"]) if parser.has_section("wsl2") else {}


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
        # Win32_Battery.BatteryStatus 2 means on mains power; no battery reports nothing.
        "on_mains_power=(@(Get-CimInstance Win32_Battery|Where-Object BatteryStatus -ne 2).Count -eq 0);"
        f"heavy_apps=@(Get-Process|Where-Object {{$_.WorkingSet64 -gt {HEAVY_MB}MB}}|"
        "Sort-Object WorkingSet64 -Descending|"
        "ForEach-Object {[pscustomobject]@{name=$_.ProcessName;"
        "mb=[math]::Round($_.WorkingSet64/1MB)}})"
        "}|ConvertTo-Json -Depth 3 -Compress"
    )
    out = run(["powershell.exe", "-NoProfile", "-Command", script], timeout=30).strip()
    try:
        return json.loads(out) if out else None
    except json.JSONDecodeError:
        return None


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
    return {
        "linux": {
            "cpu_model": cpu_model(),
            "visible_processors": os.cpu_count(),
            "memory_total_mb": meminfo_mb("MemTotal"),
            "swap_total_mb": meminfo_mb("SwapTotal"),
            "kernel": platform.release(),
            "wsl": is_wsl(),
        },
        "wslconfig": wslconfig() if is_wsl() else None,
        "windows_host": windows_host() if is_wsl() else None,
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
