"""Publish the owner-approved VLM revision. Default: offline validation only."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

from publish_plan import api, listing, render, write_index
from sync_decisions import (
    current_items,
    current_plan,
    legacy_items,
    legacy_plan,
    preserve_checks,
    publication,
    unchecked,
)
from validate_plan import ROOT, validate_plan


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--write-index", action="store_true")
    args = parser.parse_args()
    plan = current_plan()
    if "slam_revision" in plan:
        raise ValueError("The VLM publisher is historical; use publish_slam_revision.py")
    if args.apply and "publication_scope" in plan:
        allowed = set(plan["publication_scope"])
        plan["issues"] = [item for item in plan["issues"] if item["milestone"] in allowed]
        plan["milestones"] = [item for item in plan["milestones"] if item["id"] in allowed]
    order = validate_plan(plan)
    snapshot = publication()
    published = snapshot["issues"]
    for index, key in enumerate(order, 10001):
        if key not in published and not args.apply:
            published[key] = {
                "number": index,
                "html_url": f"Planning ID {key} (publication pending)",
            }
    if not args.apply:
        for item in current_items(plan, published):
            for path in item["references"]:
                if not (ROOT / path).is_file():
                    raise ValueError(f"Missing reference: {path}")
            if len(render(item, plan, published)) > 65536:
                raise ValueError(f"Body too large: {item['id']}")
        if args.write_index:
            write_index(plan, published)
        print(
            f"Validated {len(order)} tasks and {len(plan['milestones'])} roadmap indices with current ADR/workflow references."
        )
        return
    base = f"repos/{plan['repository']}"
    if api("user")["login"] != plan["owner"]:
        raise ValueError("Account mismatch")
    before = {
        x["number"]: x for x in listing(base + "/issues?state=all") if "pull_request" not in x
    }
    original = legacy_plan()
    old_items = {x["id"]: x for x in legacy_items(original, published)}
    # Preflight every known contract before any mutation, including a resumed batch.
    current = (
        {x["id"]: x for x in current_items(plan, published)}
        if all(k in published for k in order)
        else {}
    )
    for key, mapping in published.items():
        actual = before[mapping["number"]]
        expected = []
        if key in old_items:
            item = old_items[key]
            expected.append((f"[{key}] {item['title']}", render(item, original, published)))
        if key in current or key not in old_items:
            item = (
                current[key]
                if key in current
                else next(x for x in plan["issues"] if x["id"] == key)
            )
            expected.append((f"[{key}] {item['title']}", render(item, plan, published)))
        if (actual["title"], unchecked(actual["body"])) not in expected:
            raise ValueError(f"Later edit to #{actual['number']}; reconcile before publishing")
    for milestone in plan["milestones"]:
        number = snapshot["milestones"][milestone["id"]]["number"]
        live = api(base + f"/milestones/{number}")
        old = next(x for x in original["milestones"] if x["id"] == milestone["id"])
        if any(live[k] not in {old[k], milestone[k]} for k in ("title", "description")):
            raise ValueError(f"Later milestone edit: {milestone['id']}")
    labels = {x["name"] for x in listing(base + "/labels")}
    if "area:perception" not in labels:
        api(
            base + "/labels",
            "POST",
            {
                "name": "area:perception",
                "color": "5319E7",
                "description": "ARGUS perception and VLM integration",
            },
        )
    tasks = {x["id"]: x for x in plan["issues"]}
    for key in order:
        if key in published:
            continue
        item = tasks[key]
        # Read-before-create recovers a creation whose response was previously uncertain.
        matches = [
            x for x in listing(base + "/issues?state=all") if x["title"].startswith(f"[{key}] ")
        ]
        if len(matches) > 1:
            raise ValueError(f"Duplicate planning ID {key}")
        if matches and unchecked(matches[0]["body"]) != render(item, plan, published):
            raise ValueError(f"Unmapped later edit to {key}; reconcile before adopting")
        created = (
            matches[0]
            if matches
            else api(
                base + "/issues",
                "POST",
                {
                    "title": f"[{key}] {item['title']}",
                    "body": render(item, plan, published),
                    "assignees": [plan["owner"]],
                    "milestone": snapshot["milestones"][item["milestone"]]["number"],
                    "labels": [
                        f"priority:{item['priority']}",
                        f"area:{item['area']}",
                        f"type:{item['type']}",
                        "status:blocked",
                    ],
                },
            )
        )
        published[key] = {k: created[k] for k in ("id", "number", "html_url")}
        (ROOT / "planning/vlm-published.json").write_text(json.dumps(snapshot, indent=2) + "\n")
        before[created["number"]] = created
        print(f"Published {key}: {created['html_url']}", flush=True)
    for item in current_items(plan, published):
        number = published[item["id"]]["number"]
        endpoint = base + f"/issues/{number}"
        live = api(endpoint)
        if live["body"] != before[number]["body"] or live["title"] != before[number]["title"]:
            raise ValueError(f"Concurrent edit to #{number}; stopped")
        payload = {
            "title": f"[{item['id']}] {item['title']}",
            "body": preserve_checks(live["body"], render(item, plan, published)),
        }
        if any(live[k] != v for k, v in payload.items()):
            api(endpoint, "PATCH", payload)
        print(f"Updated #{number}", flush=True)
    for milestone in plan["milestones"]:
        number = snapshot["milestones"][milestone["id"]]["number"]
        api(
            base + f"/milestones/{number}",
            "PATCH",
            {k: milestone[k] for k in ("title", "description")},
        )
        parent = published[milestone["index_id"]]["number"]
        children = {x["id"] for x in listing(base + f"/issues/{parent}/sub_issues")}
        for item in plan["issues"]:
            if item["milestone"] == milestone["id"] and published[item["id"]]["id"] not in children:
                api(
                    base + f"/issues/{parent}/sub_issues",
                    "POST",
                    {"sub_issue_id": published[item["id"]]["id"]},
                )

    def read_blockers(item):
        number = published[item["id"]]["number"]
        return item["id"], {
            x["id"] for x in listing(base + f"/issues/{number}/dependencies/blocked_by")
        }

    with ThreadPoolExecutor(max_workers=4) as pool:
        blockers = dict(pool.map(read_blockers, plan["issues"]))
    for item in plan["issues"]:
        expected = {published[key]["id"] for key in item["dependencies"]}
        if blockers[item["id"]] - expected:
            raise ValueError(f"Unexpected later blocker on {item['id']}")
        for dep in item["dependencies"]:
            if published[dep]["id"] not in blockers[item["id"]]:
                api(
                    base + f"/issues/{published[item['id']]['number']}/dependencies/blocked_by",
                    "POST",
                    {"issue_id": published[dep]["id"]},
                )
    write_index(plan, published)
    print(
        "Published current contracts and native relationships; run verify_publication.py for read-back.",
        flush=True,
    )


if __name__ == "__main__":
    main()
