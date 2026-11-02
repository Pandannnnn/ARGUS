"""Validate the publication snapshot offline. This command never calls GitHub."""

import json
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def validate_plan(plan: dict) -> list[str]:
    if plan.get("schema") != "argus-plan/v1":
        raise ValueError("Unsupported plan schema")
    milestones = {item["id"]: item for item in plan["milestones"]}
    issues = {item["id"]: item for item in plan["issues"]}
    if len(issues) != len(plan["issues"]) or len(milestones) != len(plan["milestones"]):
        raise ValueError("Duplicate planning ID")
    all_ids = set(issues) | {item["index_id"] for item in milestones.values()}
    if len(all_ids) != len(issues) + len(milestones):
        raise ValueError("Duplicate index ID")
    for item in issues.values():
        if item["milestone"] not in milestones:
            raise ValueError(f"Unknown milestone: {item['id']}")
        if item["priority"] not in {"P0", "P1", "P2"}:
            raise ValueError(f"Invalid priority: {item['id']}")
        for field in (
            "title",
            "goal",
            "scope",
            "non_goals",
            "verification",
            "risks",
            "references",
        ):
            if not item.get(field):
                raise ValueError(f"Missing {field}: {item['id']}")
        if len(item["acceptance_criteria"]) < 3:
            raise ValueError(f"Insufficient acceptance criteria: {item['id']}")
        for dep in item["dependencies"]:
            if dep not in issues:
                raise ValueError(f"Unknown dependency {dep}: {item['id']}")
    try:
        sorter = TopologicalSorter({key: item["dependencies"] for key, item in issues.items()})
        sorter.prepare()
        pending = []
        ordered = []
        milestone_order = {key: index for index, key in enumerate(milestones)}
        task_order = {key: index for index, key in enumerate(issues)}
        while sorter.is_active():
            pending.extend(sorter.get_ready())
            selected = min(
                pending,
                key=lambda key: (milestone_order[issues[key]["milestone"]], task_order[key]),
            )
            pending.remove(selected)
            ordered.append(selected)
            sorter.done(selected)
        return ordered
    except CycleError as error:
        raise ValueError("Dependency cycle") from error


def load_plan() -> dict:
    return json.loads((ROOT / "planning/issues.json").read_text())


def main() -> None:
    plan = load_plan()
    order = validate_plan(plan)
    for item in plan["issues"]:
        for reference in item["references"]:
            if not (ROOT / reference).is_file():
                raise ValueError(f"Missing reference: {reference}")
    published_path = ROOT / "planning/published.json"
    if published_path.exists():
        published = json.loads(published_path.read_text())
        expected = {item["id"] for item in plan["issues"]} | {
            item["index_id"] for item in plan["milestones"]
        }
        if set(published["issues"]) != expected:
            raise ValueError("Published issue mapping does not cover the complete plan")
        numbers = [item["number"] for item in published["issues"].values()]
        if len(numbers) != len(set(numbers)):
            raise ValueError("Published issue numbers are not unique")
    print(
        f"Validated {len(order)} task contracts, {len(plan['milestones'])} indices and an acyclic dependency graph."
    )


if __name__ == "__main__":
    main()
