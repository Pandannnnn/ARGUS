"""Report demo degradation without taking flight-control action."""

import json
import os
import urllib.request
from pathlib import Path

try:
    if Path("/tmp/argus/viewer-error").exists():
        raise RuntimeError("viewer startup failed; see simulation log")
    processes = json.loads(Path("/tmp/argus/processes.json").read_text())
    for name, pid in processes.items():
        os.kill(pid, 0)
        # A zombie has exited even though its PID still exists.
        if Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1].startswith("Z"):
            raise RuntimeError(f"{name} exited")
    if "novnc" in processes:
        urllib.request.urlopen("http://127.0.0.1:6080/vnc.html", timeout=3).close()
except (OSError, ValueError, RuntimeError) as error:
    raise SystemExit(f"Demo degraded: {error}") from None
