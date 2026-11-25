"""Validate, preflight or apply the explicitly approved scoped SLAM planning migration."""

import argparse
import copy
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor

from publish_plan import api, label_definitions, listing, render, write_index
from sync_decisions import current_items, current_plan, publication
from validate_plan import ROOT, validate_plan

SNAPSHOT = ROOT / "planning/slam-published.json"
MIGRATION = ROOT / "planning/slam-migration.json"
STAGES = {"M2", "M3", "M4", "M5"}


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def git_blob_digest(value: bytes) -> str:
    header = f"blob {len(value)}\0".encode()
    return hashlib.sha1(header + value, usedforsecurity=False).hexdigest()


def plan_digest(plan: dict) -> str:
    return digest(
        json.dumps({k: v for k, v in plan.items() if k != "reference_ref"}, sort_keys=True)
    )


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def names(values):
    return sorted(x if isinstance(x, str) else x.get("name", x.get("login")) for x in values)


def signature(issue):
    milestone = issue.get("milestone")
    return {
        "title": issue["title"],
        "body_sha256": digest(issue.get("body") or ""),
        "state": issue["state"],
        "state_reason": issue.get("state_reason"),
        "milestone": milestone.get("number") if isinstance(milestone, dict) else milestone,
        "labels": names(issue.get("labels", [])),
        "assignees": names(issue.get("assignees", [])),
    }


def milestone_signature(value):
    return {k: value[k] for k in ("title", "description", "state")}


def context(plan, snapshot):
    return {**plan, "reference_ref": snapshot.get("reference_ref", "main")}


def ancestors(tasks, key):
    result = set()
    pending = list(tasks[key]["dependencies"])
    while pending:
        dep = pending.pop()
        if dep not in result:
            result.add(dep)
            pending.extend(tasks[dep]["dependencies"])
    return result


def validate_current(plan):
    order = validate_plan(plan)
    previous = json.loads((ROOT / "planning/vlm-revision.json").read_text())
    tasks = {x["id"]: x for x in plan["issues"]}
    old = {x["id"]: x for x in previous["issues"]}
    revision = plan["slam_revision"]
    if set(tasks) != set(old) | set(revision["new_task_ids"]) or len(tasks) != 57:
        raise ValueError("The approved 53 preserved + four new task inventory changed")
    for key, item in old.items():
        if item["milestone"] in {"M0", "M1"} and tasks[key] != item:
            raise ValueError(f"Completed M0/M1 task changed: {key}")
        target = revision["moved_tasks"].get(key, {}).get("to", item["milestone"])
        if tasks[key]["milestone"] != target:
            raise ValueError(f"Unapproved milestone move: {key}")
    forbidden = {
        x["id"]
        for x in plan["issues"]
        if x["id"]
        in {
            "M2-FLD01",
            "M2-DET01",
            "M2-DPT01",
            "M2-OBS02",
            "M2-QA01",
            "M3-MEM01",
            "M3-ASC01",
            "M3-CON01",
            "M5-PRO01",
            "M5-EVL01",
        }
        or "VLM" in x["id"]
        or "DAT" in x["id"]
        or "TRN" in x["id"]
        or x["milestone"] == "M4"
    }
    for key in ("M5-REP01", "M2-EVL01"):
        if ancestors(tasks, key) & forbidden:
            raise ValueError(f"Early replay/localization depends on later integration: {key}")
    optional = set(revision["conditional_task_ids"])
    for key in set(tasks) - optional:
        if ancestors(tasks, key) & optional:
            raise ValueError(f"Mandatory task depends on conditional Kimera: {key}")
    return order


def offline(plan, snapshot, write=False):
    order = validate_current(plan)
    mapping = copy.deepcopy(snapshot["issues"])
    keys = order + [m["index_id"] for m in plan["milestones"]]
    for number, key in enumerate(keys, 10001):
        mapping.setdefault(
            key, {"number": number, "html_url": f"Planning ID {key} (publication pending)"}
        )
    for item in current_items(plan, mapping):
        for path in item["references"]:
            if not (ROOT / path).is_file():
                raise ValueError(f"Missing reference: {path}")
        if len(render(item, context(plan, snapshot), mapping).encode()) > 65536:
            raise ValueError(f"Issue body too large: {item['id']}")
    if write:
        write_index(plan, snapshot["issues"])
    print(
        f"Validated {len(order)} tasks, six indices, immutable M1 and early/conditional dependency gates.",
        flush=True,
    )


def state(plan):
    base = f"repos/{plan['repository']}"
    issues = {
        x["number"]: x for x in listing(base + "/issues?state=all") if "pull_request" not in x
    }
    milestones = {x["number"]: x for x in listing(base + "/milestones?state=all")}
    return base, issues, milestones


def managed_items(plan, snapshot):
    return [x for x in current_items(plan, snapshot["issues"]) if x["milestone"] in STAGES]


def issue_payload(item, plan, snapshot):
    return {
        "title": f"[{item['id']}] {item['title']}",
        "body": render(item, context(plan, snapshot), snapshot["issues"]),
        "assignees": [plan["owner"]],
        "milestone": snapshot["milestones"][item["milestone"]]["number"],
        "labels": [
            f"priority:{item['priority']}",
            f"area:{item['area']}",
            f"type:{item['type']}",
            "status:planned",
        ],
    }


def payload_signature(payload):
    return signature({**payload, "state": "open", "state_reason": None})


def relation(base, number, suffix):
    return sorted(x["number"] for x in listing(base + f"/issues/{number}/{suffix}"))


def check_preserved(manifest, issues, milestones):
    for number, expected in manifest["preserved_issues"].items():
        actual = signature(issues[int(number)])
        allowed = [expected]
        if number == "2" and manifest.get("m1_completion"):
            allowed.append(manifest["m1_completion"]["signature"])
        if actual not in allowed:
            raise ValueError(f"Preserved issue #{number} changed; reconcile before proceeding")
    for stage in ("M0", "M1"):
        baseline = manifest["milestones"][stage]
        allowed = [baseline["signature"]]
        if stage == "M1" and (
            manifest.get("m1_milestone_closed") or manifest.get("m1_milestone_close_intent")
        ):
            allowed.append({**baseline["signature"], "state": "closed"})
        if milestone_signature(milestones[baseline["number"]]) not in allowed:
            raise ValueError(f"Preserved {stage} milestone changed")


def check_managed(item, actual, plan, snapshot):
    key = item["id"]
    allowed = [payload_signature(issue_payload(item, plan, snapshot))]
    if key in snapshot.get("created_signatures", {}):
        allowed.append(snapshot["created_signatures"][key])
    if signature(actual) not in allowed:
        raise ValueError(f"Later/concurrent owner edit to {key}; stopped without overwriting")


def preflight(plan, snapshot):
    offline(plan, snapshot)
    if api("user")["login"] != plan["owner"]:
        raise ValueError("Authenticated owner mismatch")
    repo = api(f"repos/{plan['repository']}")
    if repo["full_name"].casefold() != plan["repository"].casefold() or not repo["private"]:
        raise ValueError("Repository identity/visibility mismatch")
    base, issues, milestones = state(plan)
    for item in plan["issues"]:
        if item["milestone"] == "M1":
            issue = issues[snapshot["issues"][item["id"]]["number"]]
            if issue["state"] != "closed" or issue.get("state_reason") != "completed":
                raise ValueError("M1 child is not completed; migration preflight withheld")
    if MIGRATION.exists():
        manifest = json.loads(MIGRATION.read_text())
        if manifest["plan_sha256"] != plan_digest(plan):
            raise ValueError("Approved migration plan changed; reconcile the inventory explicitly")
        check_preserved(manifest, issues, milestones)
        for item in managed_items(plan, snapshot):
            if item["id"] in snapshot["issues"]:
                check_managed(
                    item, issues[snapshot["issues"][item["id"]]["number"]], plan, snapshot
                )
        return manifest
    stages = {m["id"]: m for m in plan["milestones"]}
    managed_keys = {i["id"] for i in managed_items(plan, snapshot)}
    for issue in issues.values():
        key = issue["title"].split("]", 1)[0].lstrip("[")
        if key in managed_keys and key not in snapshot["issues"]:
            raise ValueError(f"Existing unmapped {key}; reconcile it before creating the baseline")
    manifest = {
        "schema": "argus-slam-migration/v1",
        "repository": plan["repository"],
        "contract_issue": 78,
        "plan_sha256": plan_digest(plan),
        "managed_task_ids": [i["id"] for i in plan["issues"] if i["milestone"] in STAGES],
        "managed_index_ids": [stages[s]["index_id"] for s in ("M2", "M3", "M4", "M5")],
        "preserved_issues": {str(n): signature(i) for n, i in issues.items()},
        "milestones": {},
        "preserved_relationships": {},
        "m1_evidence": {
            "path": "docs/evidence/m1-qa01.md",
            "sha256": digest((ROOT / "docs/evidence/m1-qa01.md").read_text()),
        },
    }
    previous = json.loads((ROOT / "planning/vlm-revision.json").read_text())
    old_stages = {m["id"]: m for m in previous["milestones"]}
    for stage, mapping in snapshot["milestones"].items():
        live = milestones[mapping["number"]]
        expected = {k: old_stages[stage][k] for k in ("title", "description")}
        # Run setup was approved locally without publishing its appended milestone
        # sentences. Both precise historical versions are known, not arbitrary edits.
        before_setup = {
            **expected,
            "description": expected["description"].split(" Adds ", 1)[0],
        }
        if {k: live[k] for k in expected} not in (expected, before_setup):
            raise ValueError(f"Later {stage} milestone edit; reconcile before preflight")
        manifest["milestones"][stage] = {
            "number": mapping["number"],
            "signature": milestone_signature(live),
        }
    protected = list(snapshot["issues"].items())

    def read_links(entry):
        key, mapping = entry
        links = {"blocked_by": relation(base, mapping["number"], "dependencies/blocked_by")}
        if key.endswith("-INDEX"):
            links["children"] = relation(base, mapping["number"], "sub_issues")
        return str(mapping["number"]), links

    with ThreadPoolExecutor(max_workers=4) as pool:
        manifest["preserved_relationships"] = dict(pool.map(read_links, protected))
    save(MIGRATION, manifest)
    print(
        f"Read-only preflight recorded {len(manifest['preserved_issues'])} preserved issues and 46 future creations.",
        flush=True,
    )
    return manifest


def create(item, plan, snapshot, issues):
    key = item["id"]
    if key in snapshot["issues"]:
        check_managed(
            item,
            api(f"repos/{plan['repository']}/issues/{snapshot['issues'][key]['number']}"),
            plan,
            snapshot,
        )
        return
    payload = issue_payload(item, plan, snapshot)
    matches = [
        x
        for x in listing(f"repos/{plan['repository']}/issues?state=all")
        if "pull_request" not in x and x["title"].startswith(f"[{key}] ")
    ]
    if len(matches) > 1:
        raise ValueError(f"Duplicate planning identity: {key}")
    if matches:
        intended = snapshot.get("creation_intents", {}).get(key)
        if not intended or signature(matches[0]) != intended:
            raise ValueError(f"Unmapped later edit to {key}; cannot adopt")
        created = matches[0]
    else:
        snapshot.setdefault("creation_intents", {})[key] = payload_signature(payload)
        save(SNAPSHOT, snapshot)
        created = api(f"repos/{plan['repository']}/issues", "POST", payload)
        if signature(created) != snapshot["creation_intents"][key]:
            raise ValueError(f"Creation read-back mismatch: {key}")
    snapshot["issues"][key] = {k: created[k] for k in ("id", "number", "html_url")}
    snapshot.setdefault("created_signatures", {})[key] = signature(created)
    save(SNAPSHOT, snapshot)
    issues[created["number"]] = created
    print(f"Published {key}: {created['html_url']}", flush=True)


def ensure_relations(base, number, suffix, expected):
    current = relation(base, number, suffix)
    if set(current) - set(expected):
        raise ValueError(f"Unexpected later relationship on #{number}/{suffix}")
    for dep_number, dep_id in expected.items():
        if dep_number in current:
            continue
        field = "sub_issue_id" if suffix == "sub_issues" else "issue_id"
        api(base + f"/issues/{number}/{suffix}", "POST", {field: dep_id})
        after = relation(base, number, suffix)
        if set(after) != set(current) | {dep_number}:
            raise ValueError(f"Relationship read-back mismatch on #{number}/{suffix}")
        current = after


def reconcile_m1(plan, snapshot, manifest):
    base, issues, milestones = state(plan)
    children = [x for x in plan["issues"] if x["milestone"] == "M1"]
    mapping = snapshot["issues"]
    expected = {mapping[x["id"]]["number"] for x in children}
    if set(relation(base, 2, "sub_issues")) != expected:
        raise ValueError("M1 child inventory differs; index completion withheld")
    for item in children:
        issue = issues[mapping[item["id"]]["number"]]
        if (
            issue["state"] != "closed"
            or issue.get("state_reason") != "completed"
            or any(
                h not in issue["body"]
                for h in ("## Scope", "## Verification", "## Acceptance criteria")
            )
        ):
            raise ValueError("M1 child contract/acceptance incomplete; index completion withheld")
        wanted = {mapping[d]["number"] for d in item["dependencies"]}
        if set(relation(base, issue["number"], "dependencies/blocked_by")) != wanted:
            raise ValueError("M1 native prerequisites differ; index completion withheld")
    evidence = ROOT / manifest["m1_evidence"]["path"]
    if (
        not evidence.exists()
        or digest(evidence.read_text()) != manifest["m1_evidence"]["sha256"]
        or evidence.read_text().count("**Passed**") < 5
        or "hands-on (acceptance of record)" not in evidence.read_text()
        or issues[21]["state"] != "closed"
        or issues[21].get("state_reason") != "completed"
    ):
        raise ValueError("M1-QA01 acceptance evidence missing")
    if "m1_completion" not in manifest:
        original = issues[2]
        for number in expected:
            if f"/issues/{number}" not in original["body"]:
                raise ValueError("M1 index lacks a child link")
        body = original["body"].replace("- [ ] ", "- [x] ")
        body += (
            "\n## Index reconciliation — 2026-11-25\n\n"
            "All 14 M1 child contracts are closed, their index/native prerequisite links were read back, "
            "and accepted real-integration evidence remains in #21 and docs/evidence/m1-qa01.md. "
            "This reconciles milestone administration under #78; it adds no runtime capability or new flight claim. "
            "The separate second-flight issue #73 and platform work #75 remain independent.\n"
        )
        manifest["m1_completion"] = {
            "body": body,
            "signature": signature(
                {**original, "body": body, "state": "closed", "state_reason": "completed"}
            ),
        }
        save(MIGRATION, manifest)
    check_preserved(manifest, issues, milestones)
    target = manifest["m1_completion"]
    live_index = api(base + "/issues/2")
    if signature(live_index) not in (manifest["preserved_issues"]["2"], target["signature"]):
        raise ValueError("Concurrent edit to M1 index; completion withheld")
    if signature(live_index) != target["signature"]:
        api(
            base + "/issues/2",
            "PATCH",
            {"body": target["body"], "state": "closed", "state_reason": "completed"},
        )
        if signature(api(base + "/issues/2")) != target["signature"]:
            raise ValueError("M1 index completion read-back mismatch")
    _, issues, milestones = state(plan)
    milestone_number = snapshot["milestones"]["M1"]["number"]
    if any(
        i["state"] == "open" and i.get("milestone") and i["milestone"]["number"] == milestone_number
        for i in issues.values()
    ):
        raise ValueError("Additional open M1 work prevents milestone closure")
    manifest["m1_milestone_close_intent"] = True
    save(MIGRATION, manifest)
    if milestones[milestone_number]["state"] != "closed":
        api(base + f"/milestones/{milestone_number}", "PATCH", {"state": "closed"})
    if api(base + f"/milestones/{milestone_number}")["state"] != "closed":
        raise ValueError("M1 milestone closure read-back mismatch")
    manifest["m1_milestone_closed"] = True
    save(MIGRATION, manifest)
    print("Reconciled M1 index and milestone against accepted evidence.", flush=True)


def apply(plan, snapshot, reference_ref):
    manifest = preflight(plan, snapshot)
    if not reference_ref or not re.fullmatch(r"[0-9a-f]{40}", reference_ref):
        raise ValueError("--apply requires a full pushed --reference-ref commit")
    if snapshot.get("reference_ref", reference_ref) != reference_ref:
        raise ValueError("Publication references are already pinned to a different commit")
    tree = api(f"repos/{plan['repository']}/git/trees/{reference_ref}?recursive=1")
    blobs = {x["path"]: x.get("sha") for x in tree["tree"]}
    required = {p for i in managed_items(plan, snapshot) for p in i["references"]}
    required |= {plan["plan_source"], "docs/evidence/m1-qa01.md"}
    if tree.get("truncated") or not required <= blobs.keys():
        raise ValueError("Pushed reference commit lacks required reviewable documents")
    if any(blobs[path] != git_blob_digest((ROOT / path).read_bytes()) for path in required):
        raise ValueError("Pushed reference documents differ from the approved local content")
    snapshot["reference_ref"] = reference_ref
    save(SNAPSHOT, snapshot)
    base, issues, milestones = state(plan)
    check_preserved(manifest, issues, milestones)
    labels = {x["name"] for x in listing(base + "/labels")}
    for name, (color, description) in label_definitions(plan).items():
        if name not in labels:
            api(
                base + "/labels", "POST", {"name": name, "color": color, "description": description}
            )
    # Update only the approved future milestones, preserving each existing state.
    for m in plan["milestones"]:
        if m["id"] not in STAGES:
            continue
        number = snapshot["milestones"][m["id"]]["number"]
        live = api(base + f"/milestones/{number}")
        baseline = manifest["milestones"][m["id"]]["signature"]
        desired = {**baseline, "title": m["title"], "description": m["description"]}
        if milestone_signature(live) not in (baseline, desired):
            raise ValueError(f"Concurrent milestone edit: {m['id']}")
        if milestone_signature(live) != desired:
            api(
                base + f"/milestones/{number}",
                "PATCH",
                {k: desired[k] for k in ("title", "description")},
            )
        if milestone_signature(api(base + f"/milestones/{number}")) != desired:
            raise ValueError(f"Milestone read-back mismatch: {m['id']}")
        snapshot["milestones"][m["id"]]["title"] = m["title"]
    save(SNAPSHOT, snapshot)
    # Create parents first; their final child URLs are reconciled after all tasks exist.
    for item in managed_items(plan, snapshot):
        if item["id"].endswith("-INDEX"):
            create(item, plan, snapshot, issues)
    tasks = {x["id"]: x for x in plan["issues"]}
    for key in validate_current(plan):
        if tasks[key]["milestone"] in STAGES:
            create(tasks[key], plan, snapshot, issues)
    for item in managed_items(plan, snapshot):
        number = snapshot["issues"][item["id"]]["number"]
        live = api(base + f"/issues/{number}")
        check_managed(item, live, plan, snapshot)
        payload = issue_payload(item, plan, snapshot)
        if live["body"] != payload["body"]:
            api(base + f"/issues/{number}", "PATCH", {"body": payload["body"]})
        if signature(api(base + f"/issues/{number}")) != payload_signature(payload):
            raise ValueError(f"Issue read-back mismatch: {item['id']}")
    for m in plan["milestones"]:
        if m["id"] not in STAGES:
            continue
        expected = {
            snapshot["issues"][x["id"]]["number"]: snapshot["issues"][x["id"]]["id"]
            for x in plan["issues"]
            if x["milestone"] == m["id"]
        }
        ensure_relations(base, snapshot["issues"][m["index_id"]]["number"], "sub_issues", expected)
        print(f"Verified {m['id']} child links.", flush=True)
    for key in validate_current(plan):
        item = tasks[key]
        if item["milestone"] not in STAGES:
            continue
        expected = {
            snapshot["issues"][d]["number"]: snapshot["issues"][d]["id"]
            for d in item["dependencies"]
        }
        ensure_relations(
            base, snapshot["issues"][key]["number"], "dependencies/blocked_by", expected
        )
        print(f"Verified prerequisites for {key}.", flush=True)
    reconcile_m1(plan, snapshot, manifest)
    write_index(plan, snapshot["issues"])
    verify(plan, snapshot)


def verify(plan, snapshot):
    validate_current(plan)
    if not MIGRATION.exists():
        raise ValueError("No scoped migration baseline; run --preflight first")
    manifest = json.loads(MIGRATION.read_text())
    if manifest["plan_sha256"] != plan_digest(plan):
        raise ValueError("Current plan differs from the approved migration inventory")
    base, issues, milestones = state(plan)
    check_preserved(manifest, issues, milestones)
    if (
        not manifest.get("m1_completion")
        or signature(issues[2]) != manifest["m1_completion"]["signature"]
        or not manifest.get("m1_milestone_closed")
        or milestones[snapshot["milestones"]["M1"]["number"]]["state"] != "closed"
    ):
        raise ValueError("Final M1 index/milestone reconciliation is incomplete")
    expected_keys = {i["id"] for i in plan["issues"]} | {m["index_id"] for m in plan["milestones"]}
    if set(snapshot["issues"]) != expected_keys:
        raise ValueError("Publication mapping is incomplete or includes unapproved identities")
    for item in managed_items(plan, snapshot):
        live = issues[snapshot["issues"][item["id"]]["number"]]
        if signature(live) != payload_signature(issue_payload(item, plan, snapshot)):
            raise ValueError(f"Published contract/metadata drift: {item['id']}")
    for number, links in manifest["preserved_relationships"].items():
        if relation(base, int(number), "dependencies/blocked_by") != links["blocked_by"]:
            raise ValueError(f"Preserved prerequisites changed: #{number}")
        if "children" in links and relation(base, int(number), "sub_issues") != links["children"]:
            raise ValueError(f"Preserved children changed: #{number}")
    edges = 0
    checks = []
    for m in plan["milestones"]:
        live = milestones[snapshot["milestones"][m["id"]]["number"]]
        if any(live[k] != m[k] for k in ("title", "description")):
            raise ValueError(f"Published milestone drift: {m['id']}")
        number = snapshot["issues"][m["index_id"]]["number"]
        expected = {
            snapshot["issues"][i["id"]]["number"]
            for i in plan["issues"]
            if i["milestone"] == m["id"]
        }
        checks.append((number, "sub_issues", expected))
    for item in plan["issues"]:
        expected = {snapshot["issues"][d]["number"] for d in item["dependencies"]}
        checks.append(
            (snapshot["issues"][item["id"]]["number"], "dependencies/blocked_by", expected)
        )
        edges += len(expected)

    def read_check(entry):
        number, suffix, expected = entry
        if set(relation(base, number, suffix)) != expected:
            raise ValueError(f"Published relationship drift: #{number}/{suffix}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(read_check, checks))
    print(
        f"Verified 46 future contracts, 17 retained mappings, six indices, {edges} prerequisites and preserved unrelated records.",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preflight", action="store_true", help="Read GitHub and record a local baseline only"
    )
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--write-index", action="store_true")
    parser.add_argument(
        "--reference-ref", help="Full pushed commit containing all referenced documents"
    )
    args = parser.parse_args()
    if args.preflight and args.apply:
        parser.error("Use read-only preflight before a separate apply")
    plan, snapshot = current_plan(), publication()
    if args.apply:
        apply(plan, snapshot, args.reference_ref)
    elif args.preflight:
        preflight(plan, snapshot)
    else:
        offline(plan, snapshot, args.write_index)


if __name__ == "__main__":
    main()
