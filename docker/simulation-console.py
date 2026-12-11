"""Run the existing executor against Compose's backend, with an independent demo viewer.

Viewer exits degrade container health; they never stop the executor or PX4. This
launcher has no mission/approval API client and cannot dispatch a flight.
"""

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import time
from pathlib import Path

LAUNCH_ARGUMENT = re.compile(r"[a-z][a-z0-9_]*:=\S*")


def extra_launch_arguments(text: str) -> list[str]:
    """``ARGUS_EXECUTOR_LAUNCH_ARGS``: further ``name:=value`` executor launch arguments.

    A native external run (#101) passes #95's observation journal folders this way, e.g.
    ``detector_run:=<folder> slam_run:=<folder> observation_journal_path:=<file>``. Anything
    that is not ``name:=value`` is refused, so the variable can only set launch arguments.
    """

    words = shlex.split(text)
    bad = [w for w in words if not LAUNCH_ARGUMENT.fullmatch(w)]
    if bad:
        raise ValueError(f"ARGUS_EXECUTOR_LAUNCH_ARGS: not name:=value: {bad}")
    return words


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    run = args.run
    extra = extra_launch_arguments(os.environ.get("ARGUS_EXECUTOR_LAUNCH_ARGS", ""))
    status_dir = Path("/tmp/argus")
    status_dir.mkdir(exist_ok=True)
    (status_dir / "viewer-error").unlink(missing_ok=True)
    # The Compose volume; a native external run (#97) puts it in its own run directory.
    executor_dir = Path(os.environ.get("ARGUS_EXECUTOR_DIR") or "/data/executor")
    executor_dir.mkdir(parents=True, exist_ok=True)
    children: list[tuple[str, subprocess.Popen, object]] = []
    stopping = False

    def stop(_sig, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def start(name: str, command: list[str], env=None) -> subprocess.Popen:
        handle = (run / f"{name}.log").open("ab")
        try:
            process = subprocess.Popen(command, env=env, stdout=handle, stderr=subprocess.STDOUT)
        except OSError:
            handle.close()
            raise
        children.append((name, process, handle))
        return process

    try:
        executor = start(
            "executor",
            [
                "ros2",
                "launch",
                "argus_executor",
                "executor.launch.py",
                "with_clock_bridge:=false",
                "px4_namespace:=/uav_1",
                "uav_id:=uav-1",
                f"api_url:={os.environ['ARGUS_EXTERNAL_BACKEND']}",
                f"journal_path:={executor_dir / 'journal.sqlite'}",
                f"run_dir:={executor_dir}",
                *extra,
            ],
        )
        if os.environ.get("ARGUS_VIEWER") == "1":
            try:
                env = {k: v for k, v in os.environ.items() if k != "ARGUS_EXECUTOR_KEY"} | {
                    "DISPLAY": ":99",
                    "LIBGL_ALWAYS_SOFTWARE": "1",
                    "QT_X11_NO_MITSHM": "1",
                }
                start(
                    "xvfb", ["Xvfb", ":99", "-screen", "0", "1280x720x24", "-nolisten", "tcp"], env
                )
                deadline = time.monotonic() + 15
                while (
                    not stopping
                    and not Path("/tmp/.X11-unix/X99").exists()
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.2)
                if stopping:
                    raise InterruptedError("viewer startup interrupted by shutdown")
                # Opens the Gazebo GUI maximized and undecorated (docker/openbox-rc.xml).
                rc = Path(__file__).with_name("openbox-rc.xml")
                start("window-manager", ["openbox", "--config-file", str(rc)], env)
                start(
                    "vnc",
                    [
                        "x11vnc",
                        "-display",
                        ":99",
                        "-localhost",
                        "-rfbport",
                        "5900",
                        "-forever",
                        "-shared",
                        "-nopw",
                        # Gazebo renders with software OpenGL, which does not reliably report
                        # X DAMAGE: the browser then showed partial, stale tiles. Poll the
                        # 1280x720 framebuffer instead (x11vnc's own recommendation).
                        "-noxdamage",
                    ],
                    env,
                )
                start(
                    "novnc", ["websockify", "--web=/usr/share/novnc", "6080", "127.0.0.1:5900"], env
                )
                # PX4 generated this configuration when it started the Gazebo server.
                command = 'source "$ARGUS_DEPS/PX4-Autopilot/build/px4_sitl_default/rootfs/gz_env.sh"; exec gz sim -g'
                # Like PX4 (sitl_executor.sh), the system Gazebo GUI must not load the Gazebo
                # libraries ROS bundles under /opt/ros/<distro>/opt/gz_*: a differing copy fails
                # on undefined symbols.
                gui_libs = ":".join(
                    path
                    for path in env.get("LD_LIBRARY_PATH", "").split(":")
                    if path and not (path.startswith("/opt/ros/") and "/opt/gz_" in path)
                )
                start(
                    "gazebo-gui",
                    ["bash", "-c", command],
                    env | {"GZ_IP": "127.0.0.1", "LD_LIBRARY_PATH": gui_libs},
                )
            except OSError as error:
                # Display setup is independent of the already-running executor.
                if not stopping:
                    (status_dir / "viewer-error").write_text(str(error))
                    print(f"[docker] DEGRADED: viewer startup failed: {error}", flush=True)
        processes = {name: p.pid for name, p, _ in children}
        processes.update(
            {
                f"simulation-{i}": int(pid)
                for i, pid in enumerate(os.environ.get("ARGUS_SIMULATION_PIDS", "").split())
            }
        )
        (status_dir / "processes.json").write_text(json.dumps(processes))
        print(
            "[docker] executor running; browser viewer: "
            "http://localhost:6080/vnc.html?autoconnect=true&resize=scale",
            flush=True,
        )
        reported = set()
        while not stopping:
            if executor.poll() is not None:
                raise RuntimeError(
                    f"Executor exited ({executor.returncode}); see {run}/executor.log"
                )
            for name, process, _ in children:
                if name != "executor" and process.poll() is not None and name not in reported:
                    print(
                        f"[docker] DEGRADED: {name} exited; flight continues. See {run}/{name}.log",
                        flush=True,
                    )
                    reported.add(name)
            time.sleep(1)
    finally:
        (status_dir / "processes.json").unlink(missing_ok=True)
        for _, process, _ in reversed(children):
            if process.poll() is None:
                process.terminate()
        deadline = time.monotonic() + 15
        for _, process, _ in reversed(children):
            try:
                process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass
        for _, process, _ in children:
            if process.poll() is None:
                process.kill()
        deadline = time.monotonic() + 5
        for _, process, handle in children:
            try:
                process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                print(f"[docker] process {process.pid} did not exit after SIGKILL", flush=True)
            handle.close()


if __name__ == "__main__":
    main()
