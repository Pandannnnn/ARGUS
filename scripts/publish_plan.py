"""Explicit initial publication tool. Reads before writes; stops on uncertain failures.

GitHub issues become the current contract after publication. This tool intentionally
refuses to overwrite existing task bodies; use an explicit amendment workflow later.
"""

import argparse
import json
import subprocess
import time
from uuid import NAMESPACE_URL, uuid5

from validate_plan import ROOT, load_plan, validate_plan

LAST_WRITE = 0.0
POLICY = (
    "This issue is a planning/work contract. Publication and planning labels do not start "
    "agent workers or authorize automatic merging. Implement only the user-selected scope; "
    "record acceptance evidence against the final commit."
)
CONSTRAINTS = [
    "Follow docs/architecture.md and preserve operator authorization before flight dispatch.",
    "Keep model tools scoped, evaluator ground truth isolated, and credentials/artifacts out of Git.",
    "Distinguish controlled-adapter checks from actual model/simulator integration evidence.",
]


def api(endpoint: str, method: str = "GET", payload: dict | None = None):
    global LAST_WRITE
    if method != "GET":
        time.sleep(max(0, 1.5 - (time.monotonic() - LAST_WRITE)))
    command = [
        "gh",
        "api",
        endpoint,
        "--method",
        method,
        "-H",
        "Accept: application/vnd.github+json",
        "-H",
        "X-GitHub-Api-Version: 2026-03-10",
    ]
    if payload is not None:
        command += ["--input", "-"]
    attempts = 3 if method == "GET" else 1
    for attempt in range(attempts):
        try:
            result = subprocess.run(
                command,
                input=json.dumps(payload) if payload is not None else None,
                capture_output=True,
                text=True,
                timeout=50,
            )
        except subprocess.TimeoutExpired as error:
            if attempt + 1 == attempts:
                raise RuntimeError(
                    f"{method} {endpoint} timed out; read target state before resuming."
                ) from error
            time.sleep(1)
            continue
        transient = any(
            text in result.stderr.lower()
            for text in (
                "dial tcp",
                "i/o timeout",
                "error connecting",
                "connection reset",
                "tls handshake timeout",
                "http 502",
                "http 503",
            )
        )
        if not result.returncode or not transient or attempt + 1 == attempts:
            break
        time.sleep(1)
    if method != "GET":
        LAST_WRITE = time.monotonic()
    if result.returncode:
        raise RuntimeError(
            f"{method} {endpoint} failed; stopped without automatic write retry. "
            f"Read target state before resuming. {result.stderr.strip()}"
        )
    return json.loads(result.stdout) if result.stdout.strip() else None


def listing(endpoint: str) -> list:
    items = []
    page = 1
    while True:
        separator = "&" if "?" in endpoint else "?"
        batch = api(f"{endpoint}{separator}per_page=100&page={page}")
        items.extend(batch)
        if len(batch) < 100:
            return items
        page += 1


def spec_for(item: dict, plan: dict, published: dict) -> dict:
    repo = plan["repository"]
    revised = "slam_revision" in plan and item["milestone"] not in {"M0", "M1"}
    source = plan.get("plan_source", "planning/issues.json") if revised else "planning/issues.json"
    reference_ref = plan.get("reference_ref", "main") if revised else "main"
    return {
        "schema": "ticket-spec/v1",
        "id": str(uuid5(NAMESPACE_URL, f"https://github.com/{repo}/planning/{item['id']}")),
        "repository": repo,
        "title": f"[{item['id']}] {item['title']}",
        "goal": item["goal"],
        "context": [
            f"Planning ID: {item['id']}; milestone: {item['milestone']}; priority: {item['priority']}.",
            f"Accountable owner: @{plan['owner']}. Human review; no separate reviewer is assigned.",
            "Approved ARGUS architecture and DAGDAG-style issue setup, 2026-11-03.",
        ]
        + item.get("decision_context", []),
        "scope": item["scope"],
        "non_goals": item["non_goals"],
        "acceptance_criteria": item["acceptance_criteria"],
        "constraints": CONSTRAINTS,
        "verification": item["verification"],
        "risks": item["risks"],
        "dependencies": [
            {
                "repository": repo,
                "issue": published[dep]["number"],
                "evidence": {
                    "source": "repository_spec",
                    "locator": f"{source}: {item['id']} requires {dep}",
                },
            }
            for dep in item["dependencies"]
        ],
        "references": [
            {
                "kind": "file",
                "value": f"https://github.com/{repo}/blob/{reference_ref}/{path}",
                "verified": True,
            }
            for path in item["references"]
        ],
        "source": {
            "mode": "conversation",
            "summary": "User-approved ARGUS architecture, initial implementation scope and DAGDAG-style issue contracts.",
            **(
                {
                    "grilling_record": item["grilling_record"],
                    "human_approval": item["human_approval"],
                    "completion_evidence": "Pending for open implementation tasks; record final commit, checks, review, merge and verified acceptance.",
                }
                if "grilling_record" in item
                else {}
            ),
            "decisions": [
                "Repository setup and planning only; implementation follows selected issues.",
                POLICY,
            ]
            + item.get("decision_notes", []),
        },
        "open_questions": [],
    }


def render(item: dict, plan: dict, published: dict) -> str:
    spec = spec_for(item, plan, published)
    lines = [
        f"<!-- ticket-spec:start -->\n<!-- ticket-spec:id={spec['id']} -->",
        "## Goal",
        spec["goal"],
    ]
    for heading, key in [
        ("Context", "context"),
        ("Scope", "scope"),
        ("Non-goals", "non_goals"),
        ("Acceptance criteria", "acceptance_criteria"),
        ("Constraints", "constraints"),
        ("Verification", "verification"),
        ("Risks", "risks"),
    ]:
        prefix = "- [ ] " if key == "acceptance_criteria" else "- "
        lines += [f"## {heading}", "\n".join(prefix + value for value in spec[key])]
    lines += [
        "## Dependencies",
        "\n".join(f"- #{dep['issue']}" for dep in spec["dependencies"]) or "None.",
    ]
    lines += ["## References", "\n".join(f"- {ref['value']}" for ref in spec["references"])]
    lines += ["## Source", spec["source"]["summary"], "## Ticket policy", POLICY]
    if "grilling_record" in item:
        lines += [
            "## Grilling record",
            spec["source"]["grilling_record"],
            "## Human approval",
            spec["source"]["human_approval"],
            "## Completion evidence",
            spec["source"]["completion_evidence"],
        ]
    lines += [
        "## TicketSpec",
        "<details><summary>Canonical ticket-spec/v1</summary>\n\n```json\n"
        + json.dumps(spec, indent=2)
        + "\n```\n\n</details>",
        "<!-- ticket-spec:end -->",
    ]
    return "\n\n".join(lines) + "\n"


def ordered_tasks(plan: dict) -> list[dict]:
    if "slam_revision" not in plan:
        return plan["issues"]
    tasks = {item["id"]: item for item in plan["issues"]}
    return [tasks[key] for key in validate_plan(plan)]


def index_item(milestone: dict, plan: dict, published: dict) -> dict:
    children = [item for item in ordered_tasks(plan) if item["milestone"] == milestone["id"]]
    scope = []
    for child in children:
        link = published.get(child["id"], {}).get(
            "html_url", f"Planning ID {child['id']} (publication pending)"
        )
        scope.append(f"{child['id']}: {child['title']} — {link}")
    return {
        "id": milestone["index_id"],
        "title": f"{milestone['title']} implementation index and acceptance",
        "milestone": milestone["id"],
        "priority": "P0" if milestone["id"] in {"M0", "M1"} else "P1",
        "area": "planning",
        "type": "documentation",
        "goal": milestone["description"],
        "scope": scope,
        "non_goals": [
            "Implementing all child tasks through issue publication.",
            "Automatically starting agents or merging code.",
        ],
        "acceptance_criteria": [
            "Every child task has scope, verification, acceptance criteria and linked prerequisite issues.",
            "The index links all milestone tasks and preserves their implementation order.",
            "Milestone acceptance records actual completed criteria, final commits and real-integration evidence where required.",
        ],
        "verification": [
            "Read back children, labels, milestone and native dependency relationships.",
            "Review each child's acceptance evidence before marking the milestone complete.",
        ],
        "risks": ["An index is a planning record and does not prove its children are implemented."],
        "dependencies": [],
        "references": ["docs/architecture.md", "planning/issues.json"],
    }


def label_definitions(plan: dict) -> dict:
    definitions = {
        "priority:P0": ("B60205", "Required for the current foundation/integration milestone"),
        "priority:P1": ("D93F0B", "Required later roadmap capability"),
        "priority:P2": ("FBCA04", "Optional improvement"),
        "status:planned": ("1D76DB", "Specified work; no automatic execution"),
        "status:blocked": ("FBCA04", "Open prerequisite tasks remain"),
        "status:verified": ("0E8A16", "Acceptance evidence reviewed and completed"),
    }
    for name in {item["area"] for item in plan["issues"]} | {"planning"}:
        definitions[f"area:{name}"] = ("5319E7", f"ARGUS {name} capability")
    for name in {item["type"] for item in plan["issues"]} | {"documentation", "bug"}:
        definitions[f"type:{name}"] = ("0075CA", f"ARGUS {name} work")
    return definitions


def write_index(plan: dict, published: dict) -> None:
    lines = [
        "# ARGUS implementation index",
        "GitHub issues are the current work contracts. These links preserve the original publication order; labels do not launch workers.",
    ]
    if "slam_revision" in plan:
        lines.append(
            "M1 has accepted integration evidence. M2–M5 publication is authorized by the 2026-11-25 SLAM plan revision; each runtime task still requires explicit issue-specific owner implementation approval. Stable IDs may retain their original milestone prefix; headings show current placement."
        )
    elif "active_scope" in plan:
        lines.append(
            "Only M1 is active/open. M2–M5 GitHub issues were deleted at the owner’s request; their unpublished task specifications remain in the local plan. Do not recreate them without explicit authorization."
        )
    for milestone in plan["milestones"]:
        if milestone["id"] not in plan.get(
            "publication_scope", [m["id"] for m in plan["milestones"]]
        ):
            continue
        parent = published.get(milestone["index_id"])
        heading = (
            f"[{milestone['title']}]({parent['html_url']})"
            if parent
            else milestone["title"] + " (publication pending)"
        )
        lines += [f"## {heading}", milestone["description"]]
        for item in ordered_tasks(plan):
            if item["milestone"] != milestone["id"]:
                continue
            issue = published.get(item["id"])
            title = f"{item['id']}: {item['title']}"
            link = f"[{title}]({issue['html_url']})" if issue else title
            deps = ", ".join(item["dependencies"]) or "none"
            lines.append(f"- **{item['priority']}** {link}. Prerequisites: {deps}.")
        lines.append("")
    (ROOT / "planning/issue-index.md").write_text("\n\n".join(lines).rstrip() + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Publish the initial plan; default is offline validation",
    )
    args = parser.parse_args()
    if args.apply and (ROOT / "planning/slam-revision.json").exists():
        raise ValueError("Initial publication is historical; use publish_slam_revision.py")
    plan = load_plan()
    order = validate_plan(plan)
    if not args.apply:
        print(
            f"Dry run: {len(order)} tasks and {len(plan['milestones'])} indices; no GitHub calls."
        )
        return
    if api("user")["login"] != plan["owner"]:
        raise RuntimeError("Authenticated account does not match the approved plan owner")
    base = f"repos/{plan['repository']}"
    repo = api(base)
    if repo["full_name"].casefold() != plan["repository"].casefold():
        raise RuntimeError("Repository mismatch")
    labels = {item["name"] for item in listing(base + "/labels")}
    for name, (color, description) in label_definitions(plan).items():
        if name not in labels:
            api(
                base + "/labels", "POST", {"name": name, "color": color, "description": description}
            )
    print("Labels verified.", flush=True)
    existing_milestones = {item["title"]: item for item in listing(base + "/milestones?state=all")}
    milestones = {}
    for item in plan["milestones"]:
        milestones[item["id"]] = existing_milestones.get(item["title"]) or api(
            base + "/milestones",
            "POST",
            {"title": item["title"], "description": item["description"]},
        )
    existing = [item for item in listing(base + "/issues?state=all") if "pull_request" not in item]
    published = {}
    for item in existing:
        if item["title"].startswith("[") and "]" in item["title"]:
            key = item["title"].split("]", 1)[0][1:]
            if key in published:
                raise RuntimeError(f"Duplicate existing planning ID: {key}")
            published[key] = {field: item[field] for field in ("id", "number", "html_url")}

    def publish(item):
        if item["id"] in published:
            return
        body = render(item, plan, published)
        issue = api(
            base + "/issues",
            "POST",
            {
                "title": f"[{item['id']}] {item['title']}",
                "body": body,
                "assignees": [plan["owner"]],
                "milestone": milestones[item["milestone"]]["number"],
                "labels": [
                    f"priority:{item['priority']}",
                    f"area:{item['area']}",
                    f"type:{item['type']}",
                    "status:blocked" if item["dependencies"] else "status:planned",
                ],
            },
        )
        published[item["id"]] = {field: issue[field] for field in ("id", "number", "html_url")}
        print(f"Created {item['id']}: {issue['html_url']}", flush=True)

    for milestone in plan["milestones"]:
        publish(index_item(milestone, plan, published))
    tasks = {item["id"]: item for item in plan["issues"]}
    for key in order:
        publish(tasks[key])
    for milestone in plan["milestones"]:
        parent = published[milestone["index_id"]]
        body = render(index_item(milestone, plan, published), plan, published)
        current = api(base + f"/issues/{parent['number']}")
        if current["body"] != body:
            api(base + f"/issues/{parent['number']}", "PATCH", {"body": body})
        children = {item["id"] for item in listing(base + f"/issues/{parent['number']}/sub_issues")}
        for item in plan["issues"]:
            if item["milestone"] == milestone["id"] and published[item["id"]]["id"] not in children:
                api(
                    base + f"/issues/{parent['number']}/sub_issues",
                    "POST",
                    {"sub_issue_id": published[item["id"]]["id"]},
                )
        print(f"Linked {milestone['id']} index children.", flush=True)
    edges = 0
    for key in order:
        item = tasks[key]
        number = published[key]["number"]
        existing_blockers = {
            entry["id"] for entry in listing(base + f"/issues/{number}/dependencies/blocked_by")
        }
        for dep in item["dependencies"]:
            if published[dep]["id"] not in existing_blockers:
                api(
                    base + f"/issues/{number}/dependencies/blocked_by",
                    "POST",
                    {"issue_id": published[dep]["id"]},
                )
            edges += 1
        if edges % 10 == 0:
            print(f"Dependency links processed: {edges}", flush=True)
    expected = {item["id"] for item in plan["issues"]} | {
        item["index_id"] for item in plan["milestones"]
    }
    mapping = {key: published[key] for key in sorted(expected)}
    (ROOT / "planning/published.json").write_text(
        json.dumps(
            {
                "repository": plan["repository"],
                "issues": mapping,
                "milestones": {
                    key: {field: value[field] for field in ("number", "title", "html_url")}
                    for key, value in milestones.items()
                },
            },
            indent=2,
        )
        + "\n"
    )
    write_index(plan, published)
    print(
        f"Published {len(expected)} issues with {edges} native dependency links. Verify remote state separately.",
        flush=True,
    )


if __name__ == "__main__":
    main()
