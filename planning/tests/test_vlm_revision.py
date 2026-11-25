import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
SPEC = importlib.util.spec_from_file_location("vlm_sync", ROOT / "scripts/sync_decisions.py")
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_vlm_revision_preserves_m1_scope_and_prerequisites():
    original = MODULE.legacy_plan()
    revised = MODULE.current_plan()
    before = {x["id"]: x for x in original["issues"] if x["milestone"] == "M1"}
    after = {x["id"]: x for x in revised["issues"] if x["milestone"] == "M1"}
    assert before.keys() == after.keys()
    for key in before:
        for field in ("goal", "scope", "non_goals", "acceptance_criteria", "dependencies"):
            assert before[key][field] == after[key][field]


def test_current_plan_has_approved_supplements_and_no_backward_training_dependency():
    from validate_plan import validate_plan

    original = {x["id"] for x in MODULE.legacy_plan()["issues"]}
    plan = MODULE.current_plan()
    vlm_tasks = {
        "M2-VLM01",
        "M2-VLM02",
        "M2-SYN01",
        "M3-DAT01",
        "M3-DAT02",
        "M3-TRN01",
        "M3-VLM01",
        "M4-VLM01",
    }
    setup_tasks = {
        "M2-CFG01",
        "M2-CFG02",
        "M2-UI01",
        "M3-CFG01",
        "M4-CFG01",
        "M5-CFG01",
    }
    slam_tasks = {"M2-RES01", "M2-VIN01", "M2-EVL01", "M3-KIM01"}
    assert set(validate_plan(plan)) - original == vlm_tasks | setup_tasks | slam_tasks
    assert set(plan["run_setup_revision"]["task_ids"]) == setup_tasks
    from publish_slam_revision import ancestors

    tasks = {item["id"]: item for item in plan["issues"]}
    training = {"M3-DAT01", "M3-DAT02", "M3-TRN01", "M3-VLM01"}
    for item in plan["issues"]:
        if item["milestone"] == "M2":
            assert not ancestors(tasks, item["id"]) & training


def test_current_issue_workflow_is_present_in_readable_and_canonical_source():
    from publish_plan import render

    plan = MODULE.current_plan()
    mapping = MODULE.publication()["issues"]
    for number, item in enumerate(plan["issues"], 10001):
        mapping.setdefault(item["id"], {"number": number, "html_url": "pending"})
    for item in MODULE.current_items(plan, mapping):
        body = render(item, plan, mapping)
        spec = json.loads(body.split("```json\n")[1].split("\n```")[0])
        for key in ("grilling_record", "human_approval", "completion_evidence"):
            assert spec["source"][key] in body.split("## TicketSpec")[0]
        assert "docs/workflows/grill.md" in item["references"]


def test_deleted_roadmap_issues_are_not_reintroduced_in_current_mapping_or_index(
    tmp_path, monkeypatch
):
    import re

    import publish_plan

    # Preserve the historical restriction in its own immutable layer.
    plan = json.loads((ROOT / "planning/vlm-revision.json").read_text())
    mapping = json.loads((ROOT / "planning/vlm-published.json").read_text())["issues"]
    assert plan["publication_scope"] == ["M0", "M1"]
    assert len(mapping) == 17
    assert all(key[:2] in {"M0", "M1"} for key in mapping)
    monkeypatch.setattr(publish_plan, "ROOT", tmp_path)
    (tmp_path / "planning").mkdir()
    publish_plan.write_index(plan, mapping)
    index = (tmp_path / "planning/issue-index.md").read_text()
    numbers = {
        int(value) for value in re.findall(r"github.com/Pandannnnn/ARGUS/issues/(\d+)", index)
    }
    assert numbers == {1, 2, 7, *range(8, 22)}
