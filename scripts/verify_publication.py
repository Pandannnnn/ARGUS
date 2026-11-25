"""Read back publication plus the approved ADR amendment; no GitHub mutations."""

from publish_plan import api, listing, render
from sync_decisions import current_items, current_plan, publication, unchecked
from validate_plan import validate_plan


def main() -> None:
    plan = current_plan()
    if "slam_revision" in plan:
        from publish_slam_revision import verify

        verify(plan, publication())
        return
    validate_plan(plan)
    snapshot = publication()
    published = snapshot["issues"]
    base = f"repos/{plan['repository']}"
    repository = api(base)
    assert repository["private"], "Initial repository visibility changed"
    actual = {
        item["number"]: item
        for item in listing(base + "/issues?state=all")
        if "pull_request" not in item
    }
    if "active_scope" in plan:
        active = set(plan["active_scope"]["open_milestones"])
        for key, mapping in published.items():
            issue = actual[mapping["number"]]
            if key[:2] in active:
                assert issue["state"] == "open", f"Active issue closed: {key}"
            elif key[:2] != "M0":
                assert issue["state"] == "closed" and issue["state_reason"] == "not_planned", key
                assert "status:deferred" in {label["name"] for label in issue["labels"]}, key
    expected_items = [
        item
        for item in current_items(plan, published)
        if item["milestone"] in plan.get("publication_scope", [m["id"] for m in plan["milestones"]])
    ]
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
        if milestone["index_id"] not in published:
            continue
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
        f"{sum(m['index_id'] in published for m in plan['milestones'])} published milestone indices and {edge_count} native dependency links.",
        flush=True,
    )


if __name__ == "__main__":
    main()
