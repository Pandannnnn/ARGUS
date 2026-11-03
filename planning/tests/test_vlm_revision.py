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


def test_current_plan_has_eight_new_tasks_and_no_backward_training_dependency():
    from validate_plan import validate_plan

    original = {x["id"] for x in MODULE.legacy_plan()["issues"]}
    plan = MODULE.current_plan()
    assert len(set(validate_plan(plan)) - original) == 8
    for item in plan["issues"]:
        if item["milestone"] == "M2":
            assert not any(dep.startswith("M3-") for dep in item["dependencies"])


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
