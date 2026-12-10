"""What this UAV's runtime actually loaded, reported to the backend (#97, launch verification).

The executor forwards two readings it does not produce itself:
- the SLAM adapter's runtime identity (``/<uav>/slam/runtime``, JSON), with how long ago it
  arrived;
- the Gazebo worlds served on this host, read from Gazebo transport (``gz topic -l``) on a
  background thread, never on the flight or HTTP thread.

The backend compares them with a prepared run configuration. Nothing here affects flight.
"""

import json
import logging
import os
import re
import subprocess
import threading
import time
import uuid
from collections.abc import Callable

logger = logging.getLogger(__name__)

WORLD_TOPIC = re.compile(r"^/world/([^/\s]+)/", re.M)
WORLD_POLL_S = 10.0


def gazebo_worlds(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> list[str]:
    """The world names Gazebo transport serves (``/world/<name>/...`` topics), sorted.

    Like PX4 in ``sitl_executor.sh``, ``gz`` runs without the Gazebo libraries ROS bundles
    under ``/opt/ros/<distro>/opt/gz_*``, which can differ from the system Harmonic build.
    """

    library_path = ":".join(
        path
        for path in os.environ.get("LD_LIBRARY_PATH", "").split(":")
        if path and not (path.startswith("/opt/ros/") and "/opt/gz_" in path)
    )
    result = run(
        ["gz", "topic", "-l"],
        capture_output=True,
        text=True,
        timeout=15,
        env=os.environ | {"LD_LIBRARY_PATH": library_path},
    )
    if result.returncode != 0:
        raise RuntimeError(f"gz topic -l exited {result.returncode}: {result.stderr.strip()[:150]}")
    return sorted(set(WORLD_TOPIC.findall(result.stdout)))


class RuntimeIdentity:
    """Collects the readings; ``report()`` is called from the HTTP thread."""

    def __init__(
        self,
        px4_namespace: str,
        worlds: Callable[[], list[str]] = gazebo_worlds,
        clock: Callable[[], float] = time.monotonic,
        poll_s: float = WORLD_POLL_S,
    ) -> None:
        self.px4_namespace = px4_namespace
        self.instance_id = str(uuid.uuid4())
        self.worlds = worlds
        self.clock = clock
        self.poll_s = poll_s
        self._lock = threading.Lock()
        self._sequence = 0
        self._slam: dict | None = None
        self._slam_at: float | None = None
        self._world_names: list[str] = []
        self._world_at: float | None = None
        self._world_error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def on_slam_runtime(self, text: str) -> None:
        try:
            identity = json.loads(text)
        except ValueError:
            logger.warning("ignored a SLAM runtime identity that is not JSON")
            return
        if isinstance(identity, dict):
            with self._lock:
                self._slam, self._slam_at = identity, self.clock()

    def read_world(self) -> None:
        try:
            names = self.worlds()
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            with self._lock:
                self._world_error = str(error)[:200]
            return
        with self._lock:
            self._world_names, self._world_at, self._world_error = names, self.clock(), None

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.is_set():
                self.read_world()
                self._stop.wait(self.poll_s)

        self._thread = threading.Thread(target=loop, name="argus-runtime", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def report(self) -> dict:
        now = self.clock()
        with self._lock:
            self._sequence += 1
            slam = None
            if self._slam is not None:
                slam = self._slam | {"received_age_s": round(now - self._slam_at, 3)}
            return {
                "executor_instance_id": self.instance_id,
                "sequence": self._sequence,
                "px4_namespace": self.px4_namespace,
                "world": {
                    "names": list(self._world_names),
                    "age_s": None if self._world_at is None else round(now - self._world_at, 3),
                    "error": self._world_error,
                },
                "slam": slam,
            }
