"""Validate the current plan and route explicitly approved publication by plan layer.

The SLAM migration is current; VLM and original ADR helpers preserve historical
snapshots. External writes require the current scoped publisher's preflight.
"""

import argparse
import copy
import json
import re

from publish_plan import api, index_item, render, write_index
from validate_plan import ROOT, load_plan, validate_plan


def amendment() -> dict:
    value = json.loads((ROOT / "planning/decision-amendment.json").read_text())
    if value.get("schema") != "argus-decision-amendment/v1":
        raise ValueError("Unsupported decision amendment")
    original = load_plan()
    expected = {item["id"] for item in original["issues"]} | {
        item["index_id"] for item in original["milestones"]
    }
    if set(value["issue_adrs"]) != expected:
        raise ValueError("Decision amendment must cover every task and milestone index")
    if set(value["milestones"]) != {item["id"] for item in original["milestones"]}:
        raise ValueError("Decision amendment must cover every milestone")
    for reference in value["common_references"] + [
        path for paths in value["issue_adrs"].values() for path in paths
    ]:
        if not (ROOT / reference).is_file():
            raise ValueError(f"Missing decision reference: {reference}")
    return value


def amend_item(item: dict, supplement: dict) -> dict:
    item = copy.deepcopy(item)
    item["references"] = list(
        dict.fromkeys(
            item["references"]
            + supplement["common_references"]
            + supplement["issue_adrs"][item["id"]]
        )
    )
    stage = (
        "Initial implementation: this M1 contract excludes SLAM, person detection, VLM "
        "reasoning/training and image-training-dataset preprocessing."
        if item["milestone"] == "M1"
        else "Foundation documentation; this supplement does not reopen completed M0 work."
        if item["milestone"] == "M0"
        else "Later roadmap contract, outside the M1 initial implementation."
    )
    item["decision_context"] = supplement["common_context"] + [stage]
    item["decision_notes"] = supplement["common_decisions"]
    return item


def legacy_plan() -> dict:
    plan = load_plan()
    supplement = amendment()
    for milestone in plan["milestones"]:
        milestone.update(supplement["milestones"][milestone["id"]])
    plan["issues"] = [amend_item(item, supplement) for item in plan["issues"]]
    return plan


def legacy_items(plan: dict, published: dict) -> list[dict]:
    supplement = amendment()
    return plan["issues"] + [
        amend_item(index_item(item, plan, published), supplement) for item in plan["milestones"]
    ]


def current_plan() -> dict:
    slam_path = ROOT / "planning/slam-revision.json"
    if slam_path.exists():
        return json.loads(slam_path.read_text())
    path = ROOT / "planning/vlm-revision.json"
    return json.loads(path.read_text()) if path.exists() else legacy_plan()


def publication() -> dict:
    slam_path = ROOT / "planning/slam-published.json"
    if (ROOT / "planning/slam-revision.json").exists() and slam_path.exists():
        return json.loads(slam_path.read_text())
    path = ROOT / "planning/vlm-published.json"
    return (
        json.loads(path.read_text())
        if path.exists()
        else json.loads((ROOT / "planning/published.json").read_text())
    )


def current_items(plan: dict, published: dict) -> list[dict]:
    if not (ROOT / "planning/vlm-revision.json").exists():
        return legacy_items(plan, published)
    items = copy.deepcopy(plan["issues"])
    for milestone in plan["milestones"]:
        item = index_item(milestone, plan, published)
        item["references"] += [
            "docs/adr/README.md",
            "docs/decisions/vlm-plan-revision.md",
            "docs/workflows/grill.md",
        ]
        item["decision_context"] = [
            "Approved VLM revision: M1 unchanged; later VLM integration and fine-tuning/evaluation required."
        ]
        item["grilling_record"] = (
            "Original interview and VLM revision Q1–Q22 recorded in docs/decisions/. Index publication does not implement its children."
        )
        item["human_approval"] = (
            "Planning/documentation approval recorded in the owner conversation. Open child tasks require explicit issue-specific implementation authorization."
        )
        if "slam_revision" in plan and milestone["id"] in {"M2", "M3", "M4", "M5"}:
            item["references"] += [
                "docs/decisions/slam-plan-revision.md",
                "docs/slam-interface.md",
                "docs/adr/0025-visual-inertial-pipeline-comparison.md",
                "docs/adr/0026-causal-pose-history-and-initialization.md",
                "docs/adr/0027-replay-first-controlled-experiments.md",
            ]
            item["references"] = [
                plan["plan_source"] if path == "planning/issues.json" else path
                for path in item["references"]
            ]
            item["decision_context"] += [
                "Owner-approved SLAM revision, 2026-11-25: planning migration only; no runtime worker or implementation authorization."
            ]
            item["grilling_record"] = (
                "SLAM revision Q1-Q15 and complete-plan approval are recorded in docs/decisions/slam-plan-revision.md."
            )
            item["human_approval"] = (
                "Phase 3 planning/GitHub migration approved on 2026-11-25 (#78). Child runtime tasks require separate owner implementation approval."
            )
        items.append(item)
    return items


def unchecked(body: str) -> str:
    return re.sub(r"(?m)^- \[[xX]\] ", "- [ ] ", body)


def preserve_checks(body: str, desired: str) -> str:
    for line in re.findall(r"(?m)^- \[[xX]\] .+$", body):
        unchecked_line = "- [ ] " + line[6:]
        if unchecked_line not in desired.splitlines():
            raise ValueError("A completed criterion changed; reconcile it explicitly")
        desired = desired.replace(unchecked_line + "\n", line + "\n")
    return desired


def replacement(existing: dict, original: dict, desired: dict) -> dict:
    if existing["title"] not in {original["title"], desired["title"]}:
        raise ValueError(f"Issue #{existing['number']} has a later title edit; stopped")
    if unchecked(existing["body"]) not in {original["body"], desired["body"]}:
        raise ValueError(f"Issue #{existing['number']} has a later body edit; stopped")
    return {
        "title": desired["title"],
        "body": preserve_checks(existing["body"], desired["body"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Amend existing GitHub contracts")
    parser.add_argument("--reference-ref", help="Pushed document commit for current publication")
    parser.add_argument(
        "--write-index", action="store_true", help="Regenerate the local issue index"
    )
    args = parser.parse_args()
    if (ROOT / "planning/slam-revision.json").exists():
        from publish_slam_revision import main as slam_main

        slam_main()
        return
    if (ROOT / "planning/vlm-revision.json").exists():
        from publish_vlm_revision import main as revision_main

        revision_main()
        return
    plan = current_plan()
    validate_plan(plan)
    snapshot = json.loads((ROOT / "planning/published.json").read_text())
    published = snapshot["issues"]
    items = current_items(plan, published)
    original = load_plan()
    originals = {
        item["id"]: item
        for item in original["issues"]
        + [index_item(value, original, published) for value in original["milestones"]]
    }
    for item in items:
        if len(render(item, plan, published)) > 65536:
            raise ValueError(f"Issue body too large: {item['id']}")
    print(f"Validated ADR references and rendered {len(items)} amended contracts.", flush=True)
    if args.write_index:
        write_index(plan, published)
    if not args.apply:
        return
    base = f"repos/{plan['repository']}"
    # Preflight the whole batch before the first external write.
    pending = []
    for item in items:
        number = published[item["id"]]["number"]
        live = api(base + f"/issues/{number}")
        old = originals[item["id"]]
        baseline = {
            "title": f"[{old['id']}] {old['title']}",
            "body": render(old, original, published),
        }
        desired = {
            "title": f"[{item['id']}] {item['title']}",
            "body": render(item, plan, published),
        }
        payload = replacement(live, baseline, desired)
        pending.append((number, live, payload))
    milestones = []
    for value in plan["milestones"]:
        number = snapshot["milestones"][value["id"]]["number"]
        live = api(base + f"/milestones/{number}")
        old = next(item for item in original["milestones"] if item["id"] == value["id"])
        for field in ("title", "description"):
            if live[field] not in {old[field], value[field]}:
                raise ValueError(f"Milestone {value['id']} has a later {field} edit; stopped")
        milestones.append((number, live, {key: value[key] for key in ("title", "description")}))
    for collection, entries in (("issues", pending), ("milestones", milestones)):
        for number, baseline, payload in entries:
            endpoint = base + f"/{collection}/{number}"
            live = api(endpoint)
            if any(live[key] != baseline[key] for key in payload):
                raise ValueError(f"Concurrent edit to {collection}/{number}; stopped")
            if any(live[key] != value for key, value in payload.items()):
                api(endpoint, "PATCH", payload)
            verified = api(endpoint)
            if any(verified[key] != value for key, value in payload.items()):
                raise ValueError(f"Read-back mismatch for {collection}/{number}; stopped")
            print(f"Verified {collection}/{number}", flush=True)


if __name__ == "__main__":
    main()
