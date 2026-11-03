"""Read back publication plus the approved ADR amendment; no GitHub mutations."""

import json

from publish_plan import api, listing, render
from sync_decisions import current_items, current_plan, unchecked
from validate_plan import ROOT, validate_plan


def main() -> None:
    plan = current_plan()
    validate_plan(plan)
    snapshot = json.loads((ROOT / "planning/published.json").read_text())
    published = snapshot["issues"]
    base = f"repos/{plan['repository']}"
    repository = api(base)
    assert repository["private"], "Initial repository visibility changed"
    actual = {
        item["number"]: item
        for item in listing(base + "/issues?state=all")
        if "pull_request" not in item
    }
    expected_items = current_items(plan, published)
    assert len(actual) == len(expected_items), "Unexpected issue count"
    edge_count = 0
    for index, item in enumerate(expected_items, 1):
        number = published[item["id"]]["number"]
        issue = actual[number]
        assert issue["title"] == f"[{item['id']}] {item['title']}"
        assert unchecked(issue["body"]) == render(item, plan, published)
        assert plan["owner"] in {person["login"] for person in issue["assignees"]}
        assert issue["milestone"]["number"] == snapshot["milestones"][item["milestone"]]["number"]
        labels = {label["name"] for label in issue["labels"]}
        assert {
            f"priority:{item['priority']}",
            f"area:{item['area']}",
            f"type:{item['type']}",
        } <= labels
        assert "agent:ready" not in labels, "Unexpected automatic-dispatch authorization"
        blockers = listing(base + f"/issues/{number}/dependencies/blocked_by")
        assert {entry["number"] for entry in blockers} == {
            published[dep]["number"] for dep in item["dependencies"]
        }
        edge_count += len(blockers)
        if index % 10 == 0:
            print(f"Verified {index}/{len(expected_items)} issue contracts.", flush=True)
    for milestone in plan["milestones"]:
        metadata = api(base + f"/milestones/{snapshot['milestones'][milestone['id']]['number']}")
        assert metadata["title"] == milestone["title"]
        assert metadata["description"] == milestone["description"]
        number = published[milestone["index_id"]]["number"]
        children = listing(base + f"/issues/{number}/sub_issues")
        expected = {
            published[item["id"]]["number"]
            for item in plan["issues"]
            if item["milestone"] == milestone["id"]
        }
        assert {child["number"] for child in children} == expected
    print(
        f"Verified private repository, {len(expected_items)} issue bodies/assignments/labels, "
        f"{len(plan['milestones'])} milestone indices and {edge_count} native dependency links.",
        flush=True,
    )


if __name__ == "__main__":
    main()
