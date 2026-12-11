"""M2-EVL01 (#100): the sealed true path stays evaluator-only (static and import guards).

- No SLAM, replay or runtime code names the sidecar, its files or PX4's logged truth topics;
  the replay package's own writer module is the one exception, and only the recorder calls it.
- Across the repository's code, only that writer and the #100 evaluator (its scorer, and its
  recording flight's acceptance listing) touch the sidecar.
- The scorer's import closure holds no detector, depth, memory, VLM or fleet code.
"""

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOKENS = ("evaluation/truth", "true-path", "_groundtruth", "truth_sidecar")
"""The sidecar's location and files, PX4's logged truth topics, and the writer module."""
WRITER = "experiments/replay/argus_replay/truth_sidecar.py"
RECORDER = "experiments/replay/argus_replay/record.py"
SCORER = ("experiments/evaluation/slam_score.py",)
FLIGHT = "experiments/evaluation/scripts/evl01_flight.sh"
"""The #100 recording flight: it only lists the sidecar's files for its acceptance printout."""
CODE = {
    ".py",
    ".sh",
    ".cpp",
    ".hpp",
    ".h",
    ".c",
    ".yaml",
    ".yml",
    ".json",
    ".xml",
    ".patch",
    ".msg",
    ".txt",
    ".launch",
}
SLAM_REPLAY_RUNTIME = ("experiments/slam", "experiments/replay", "runtime")


def code_files(*roots: str):
    for root in roots:
        for path in sorted((ROOT / root).rglob("*")):
            rel = path.relative_to(ROOT).as_posix()
            if (
                path.is_file()
                and path.suffix in CODE
                and not any(
                    part in ("tests", "test", "build", "install", "log", "__pycache__")
                    for part in path.parts
                )
            ):
                yield rel, path


def test_slam_replay_and_runtime_code_never_reference_the_true_path():
    offenders = []
    for rel, path in code_files(*SLAM_REPLAY_RUNTIME):
        if rel == WRITER:
            continue
        text = path.read_text(errors="ignore")
        allowed = {"truth_sidecar"} if rel == RECORDER else set()
        offenders += [f"{rel}: {t}" for t in TOKENS if t in text and t not in allowed]
    assert not offenders, offenders


def test_only_the_recorder_calls_the_writer_and_only_the_scorer_reads_the_sidecar():
    users = set()
    for rel, path in code_files(
        "apps", "packages", "runtime", "experiments", "simulation", "scripts", "docker"
    ):
        text = path.read_text(errors="ignore")
        if any(t in text for t in TOKENS):
            users.add(rel)
    assert users == {WRITER, RECORDER, *SCORER, FLIGHT}, sorted(users)
    # The recorder names the writer module only (no sidecar path, file or topic).
    text = (ROOT / RECORDER).read_text()
    assert [t for t in TOKENS if t in text] == ["truth_sidecar"]


def test_online_code_has_the_sidecar_in_its_answer_key_guard():
    """simulation/tests/test_flood_scene.py's online guard covers the sidecar (extended, not weakened)."""

    sys.path.insert(0, str(ROOT / "simulation/tests"))
    import test_flood_scene as guard

    assert {"evaluation/truth", "true-path"} <= set(guard.FORBIDDEN)
    assert {"apps/backend/src", "runtime/ros2_ws/src", "packages/contracts/src"} <= set(
        guard.ONLINE
    )


@pytest.mark.parametrize("name", ["/data/evaluation/truth/rec/true-path.jsonl", "true-path.json"])
def test_the_alignment_refuses_the_sidecar_as_a_reference(name):
    from argus_slam.common import aligner as alg
    from argus_slam.common import alignment as al

    with pytest.raises(al.RefusedSource):
        alg.check_reference_topic(name)


FORBIDDEN_IMPORTS = (
    "argus_detection",
    "argus_depth",
    "argus_vlm",
    "argus_backend",
    "argus_contracts",
)
FORBIDDEN_WORDS = ("memory", "fleet", "detect", "depth", "vlm", "openclaw")


def test_the_scorer_imports_no_detector_depth_memory_vlm_or_fleet_code():
    code = (
        "import sys, json; sys.path.insert(0, 'experiments/evaluation');"
        "import slam_score;"
        "print(json.dumps(sorted(m for m in sys.modules if m.startswith('argus') or m.startswith('slam'))))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    mods = json.loads(out)
    assert "slam_score" in mods and "argus_slam.common.aligner" in mods
    assert not [m for m in mods if m.startswith(FORBIDDEN_IMPORTS)], mods
    assert not [m for m in mods if any(w in m.lower() for w in FORBIDDEN_WORDS)], mods
    # And statically: the scorer files import only the standard library, NumPy, the shared
    # SLAM geometry/alignment, the writer's layout constants and each other.
    allowed = {"numpy", "slam_metrics", "argus_replay", "argus_slam"}
    for rel in (
        *SCORER,
        "experiments/evaluation/slam_metrics.py",
        "experiments/evaluation/slam_pilot.py",
    ):
        tree = ast.parse((ROOT / rel).read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                top = n.split(".")[0]
                assert top in allowed or top in sys.stdlib_module_names, (rel, n)
                if top == "argus_slam":
                    assert n.startswith("argus_slam.common"), (rel, n)
                if top == "argus_replay":
                    assert n == "argus_replay", (rel, n)
