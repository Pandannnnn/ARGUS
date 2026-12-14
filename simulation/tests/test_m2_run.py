"""DOC-M2RUN01 (#164): the M2 launcher refuses to start on a failed preflight or a missing session.

These run `simulation/scripts/m2_run.sh` against an empty data folder: nothing is started.
A real start (backend and dashboard up, then stopped by PID) is recorded in the evidence.
"""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "simulation/scripts/m2_run.sh"


def run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(
        os.environ,
        ARGUS_DATA=str(tmp_path / "data"),
        ARGUS_HEAVY_LOCK=str(tmp_path / "heavy.lock"),
    )
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_the_launcher_refuses_when_the_preflight_fails(tmp_path):
    # No generated scene, Fuel cache or session in this data folder.
    result = run(tmp_path, "up", "m2-test")
    assert result.returncode == 2
    assert "FAIL  scene" in result.stdout
    assert "FAIL  people models" in result.stdout
    assert "refusing to start: fix the problems above" in result.stdout
    assert not (tmp_path / "data/runs/m2-test").exists()
    assert not (tmp_path / "heavy.lock").exists()  # the lock is taken only after a pass


def test_the_launcher_never_reuses_a_session(tmp_path):
    (tmp_path / "data/runs/m2-test").mkdir(parents=True)
    result = run(tmp_path, "up", "m2-test")
    assert result.returncode == 1
    assert "use a new session name" in result.stdout


@pytest.mark.parametrize("part", ["stack", "slam", "perception", "report", "view"])
def test_the_other_terminals_need_the_launchers_session(tmp_path, part):
    result = run(tmp_path, part, "m2-test")
    assert result.returncode == 1
    assert "no session" in result.stdout
    assert "m2_run.sh up m2-test" in result.stdout


def test_a_session_name_cannot_leave_the_runs_folder(tmp_path):
    result = run(tmp_path, "up", "../escape")
    assert result.returncode == 1
    assert "a session name uses letters" in result.stdout


def test_the_script_stops_only_its_own_processes_and_prints_no_token():
    text = SCRIPT.read_text()
    for pattern_kill in ("pkill", "pgrep", "killall"):
        assert pattern_kill not in text
    # Tokens stay in variables: the only way the gateway token is read is into the backend's
    # environment, and principal tokens come from argus-admin into variables.
    assert text.count("argus-gateway.token") == 1
    assert 'echo "$EX"' not in text and 'echo "$OP"' not in text


# ---------------------------------------------------------------- no SLAM (#190)


def test_a_session_has_no_slam_by_default_and_skips_the_orbslam3_check(tmp_path):
    result = run(tmp_path, "up", "m2-test")
    assert "SLAM none" in result.stdout
    assert "skip  orb-slam3: no SLAM in this run" in result.stdout
    assert "FAIL  orb-slam3" not in result.stdout


def test_the_slam_choice_is_none_or_orbslam3(tmp_path):
    result = run(tmp_path, "up", "m2-test", "--slam", "vins")
    assert result.returncode == 1
    assert "--slam is none (the default) or orbslam3" in result.stdout


def test_a_session_with_no_slam_has_no_orbslam3_terminal(tmp_path):
    session = tmp_path / "data/runs/m2-test"
    session.mkdir(parents=True)
    (session / "session.env").write_text("M2_SLAM=none\n")
    result = run(tmp_path, "slam", "m2-test")
    assert result.returncode == 1
    assert "has no SLAM (#190)" in result.stdout and "--slam orbslam3" in result.stdout


def test_without_slam_the_parts_need_no_slam_folder():
    text = SCRIPT.read_text()
    # The journal, the perception terminal, the read-back and the pass marks all branch on it.
    assert 'if [ "$M2_SLAM" = orbslam3 ]; then JOURNAL+=" slam_run:=$E/slam"' in text
    assert "SYNC_ARGS=(--no-slam)" in text
    assert 'MARKS_ARGS=(--out "$E/pass-marks.json")' in text
