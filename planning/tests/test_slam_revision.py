"""Approved-plan invariants and publication recovery against controlled GitHub state."""

import copy
import importlib
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
migration = importlib.import_module("publish_slam_revision")
render = importlib.import_module("publish_plan").render
current_items = importlib.import_module("sync_decisions").current_items
current_plan = importlib.import_module("sync_decisions").current_plan


def old_publication():
    return json.loads((ROOT / "planning/vlm-published.json").read_text())


class GitHub:
    def __init__(self, plan, snapshot):
        self.plan = plan
        self.issues = {}
        self.children = {}
        self.blockers = {}
        self.writes = []
        self.uncertain_create = None
        self.stale_reference = False
        self.fail_m1_close = None
        old = json.loads((ROOT / "planning/vlm-revision.json").read_text())
        old_items = {i["id"]: i for i in current_items(old, snapshot["issues"])}
        self.milestones = {
            snapshot["milestones"][m["id"]]["number"]: {
                **m,
                "number": snapshot["milestones"][m["id"]]["number"],
                "state": "closed" if m["id"] == "M0" else "open",
            }
            for m in old["milestones"]
        }
        for key, entry in snapshot["issues"].items():
            item = old_items[key]
            number = entry["number"]
            self.issues[number] = {
                **entry,
                "title": f"[{key}] {item['title']}",
                "body": render(item, old, snapshot["issues"]),
                "state": "open" if key == "M1-INDEX" else "closed",
                "state_reason": None if key == "M1-INDEX" else "completed",
                "milestone": {"number": snapshot["milestones"][item["milestone"]]["number"]},
                "labels": [{"name": "status:verified"}],
                "assignees": [{"login": plan["owner"]}],
            }
            self.blockers[number] = {snapshot["issues"][d]["number"] for d in item["dependencies"]}
            if key.endswith("-INDEX"):
                self.children[number] = {
                    snapshot["issues"][i["id"]]["number"]
                    for i in old["issues"]
                    if i["milestone"] == item["milestone"]
                }
        for number in (70, 73, 75, 78):
            self.issues[number] = {
                "id": 10000 + number,
                "number": number,
                "html_url": f"https://github.com/test/issues/{number}",
                "title": f"Independent work {number}",
                "body": "Owner's independent contract",
                "state": "open",
                "state_reason": None,
                "milestone": None,
                "labels": [],
                "assignees": [],
            }
        self.labels = set(migration.label_definitions(plan))

    def listing(self, endpoint):
        path = endpoint.split("?", 1)[0]
        if path.endswith("/issues"):
            result = list(self.issues.values())
        elif path.endswith("/milestones"):
            result = list(self.milestones.values())
        elif path.endswith("/labels"):
            result = [{"name": name} for name in self.labels]
        else:
            number = int(path.split("/issues/", 1)[1].split("/", 1)[0])
            collection = self.children if path.endswith("/sub_issues") else self.blockers
            result = [self.issues[n] for n in collection.get(number, set())]
        return copy.deepcopy(result)

    def api(self, endpoint, method="GET", payload=None):
        if method != "GET":
            self.writes.append((endpoint, method, copy.deepcopy(payload)))
        if endpoint == "user":
            return {"login": self.plan["owner"]}
        if endpoint == f"repos/{self.plan['repository']}":
            return {"full_name": self.plan["repository"], "private": True}
        if "/git/trees/" in endpoint:
            paths = {p for i in self.plan["issues"] for p in i["references"]}
            paths |= {self.plan["plan_source"], "docs/evidence/m1-qa01.md"}
            return {
                "tree": [
                    {
                        "path": p,
                        "sha": "0" * 40
                        if self.stale_reference and p == self.plan["plan_source"]
                        else migration.git_blob_digest((ROOT / p).read_bytes()),
                    }
                    for p in paths
                ],
                "truncated": False,
            }
        if endpoint.endswith("/issues") and method == "POST":
            number = max(self.issues) + 1
            issue = {
                **copy.deepcopy(payload),
                "milestone": {"number": payload["milestone"]},
                "labels": [{"name": label} for label in payload["labels"]],
                "assignees": [{"login": owner} for owner in payload["assignees"]],
                "number": number,
                "id": 10000 + number,
                "html_url": f"https://github.com/test/issues/{number}",
                "state": "open",
                "state_reason": None,
            }
            self.issues[number] = issue
            if self.uncertain_create and issue["title"].startswith(f"[{self.uncertain_create}]"):
                self.uncertain_create = None
                raise RuntimeError("Uncertain write: response lost after creation")
            return copy.deepcopy(issue)
        if "/milestones/" in endpoint:
            value = self.milestones[int(endpoint.rsplit("/", 1)[1])]
            fail = (
                self.fail_m1_close if method == "PATCH" and payload == {"state": "closed"} else None
            )
            if fail:
                self.fail_m1_close = None
                if fail == "before":
                    raise RuntimeError("Milestone close response lost before mutation")
            if method == "PATCH":
                value.update(payload)
            if fail == "after":
                raise RuntimeError("Milestone close response lost after mutation")
            return copy.deepcopy(value)
        if "/issues/" in endpoint:
            suffix = endpoint.split("/issues/", 1)[1]
            number = int(suffix.split("/", 1)[0])
            if "/" not in suffix:
                if method == "PATCH":
                    self.issues[number].update(copy.deepcopy(payload))
                return copy.deepcopy(self.issues[number])
            collection = self.children if suffix.endswith("sub_issues") else self.blockers
            target_id = next(iter(payload.values()))
            target_number = next(n for n, i in self.issues.items() if i["id"] == target_id)
            collection.setdefault(number, set()).add(target_number)
            return {}
        raise AssertionError((endpoint, method, payload))


@pytest.fixture
def environment(tmp_path, monkeypatch):
    plan = current_plan()
    snapshot = old_publication()
    snapshot["plan_source"] = plan["plan_source"]
    snapshot["publication_scope"] = plan["publication_scope"]
    github = GitHub(plan, snapshot)
    monkeypatch.setattr(migration, "SNAPSHOT", tmp_path / "snapshot.json")
    monkeypatch.setattr(migration, "MIGRATION", tmp_path / "migration.json")
    monkeypatch.setattr(migration, "api", github.api)
    monkeypatch.setattr(migration, "listing", github.listing)
    monkeypatch.setattr(migration, "write_index", lambda *_: None)
    return plan, snapshot, github


def test_early_scoring_remains_independent_and_optional_method_is_not_required():
    plan = current_plan()
    assert len(migration.validate_current(plan)) == 57
    tasks = {i["id"]: i for i in plan["issues"]}
    assert tasks["M3-ORB01"]["milestone"] == "M2"
    assert tasks["M5-REP01"]["milestone"] == "M2"
    assert tasks["M5-EVL01"]["milestone"] == "M5"
    assert {"M3-MEM01", "M2-DET01", "M3-VLM01", "M4-FRM01"}.isdisjoint(
        migration.ancestors(tasks, "M2-EVL01")
    )


@pytest.mark.parametrize("failure", ["memory", "optional", "m1"])
def test_unapproved_dependency_or_completed_contract_changes_are_rejected(failure):
    plan = current_plan()
    tasks = {i["id"]: i for i in plan["issues"]}
    if failure == "memory":
        tasks["M2-EVL01"]["dependencies"].append("M3-MEM01")
    elif failure == "optional":
        tasks["M5-PRO01"]["dependencies"].append("M3-KIM01")
    else:
        tasks["M1-SIM01"]["scope"].append("New runtime obligation")
    with pytest.raises(ValueError):
        migration.validate_current(plan)


def test_offline_validation_and_read_only_preflight_do_not_mutate_github(environment):
    plan, snapshot, github = environment
    migration.offline(plan, snapshot)
    migration.preflight(plan, snapshot)
    assert github.writes == []


def test_scoped_publication_preserves_old_work_and_reconciles_only_m1_index(environment):
    plan, snapshot, github = environment
    before = copy.deepcopy(github.issues)
    migration.apply(plan, snapshot, "a" * 40)
    assert len(snapshot["issues"]) == 63
    assert len(github.issues) - len(before) == 46
    for number, issue in before.items():
        if number != 2:
            assert github.issues[number] == issue
    assert github.issues[2]["state"] == "closed"
    assert "- [ ] " not in github.issues[2]["body"]
    assert github.milestones[2]["state"] == "closed"
    assert all(
        f"/blob/{'a' * 40}/" in github.issues[m["number"]]["body"]
        for k, m in snapshot["issues"].items()
        if k not in old_publication()["issues"]
    )
    assert not any("/comments" in path for path, _, _ in github.writes)
    writes = len(github.writes)
    migration.apply(plan, snapshot, "a" * 40)
    assert len(github.writes) == writes


def test_uncertain_create_is_adopted_after_readback_without_duplicate(environment):
    plan, snapshot, github = environment
    github.uncertain_create = "M2-RES01"
    with pytest.raises(RuntimeError, match="response lost"):
        migration.apply(plan, snapshot, "a" * 40)
    assert "M2-RES01" not in snapshot["issues"]
    migration.apply(plan, snapshot, "a" * 40)
    creations = Counter(
        payload["title"].split("]", 1)[0]
        for _, method, payload in github.writes
        if method == "POST" and "title" in payload
    )
    assert creations["[M2-RES01"] == 1
    assert len(snapshot["issues"]) == 63


def test_later_owner_edit_stops_resume_before_any_mutation(environment):
    plan, snapshot, github = environment
    migration.apply(plan, snapshot, "a" * 40)
    number = snapshot["issues"]["M2-RES01"]["number"]
    github.issues[number]["body"] += "\nOwner's later amendment\n"
    count = len(github.writes)
    with pytest.raises(ValueError, match="owner edit"):
        migration.apply(plan, snapshot, "a" * 40)
    assert len(github.writes) == count


def test_missing_m1_native_evidence_prevents_index_closure(environment):
    plan, snapshot, github = environment
    migration.preflight(plan, snapshot)
    manifest = json.loads(migration.MIGRATION.read_text())
    github.children[2].remove(8)
    count = len(github.writes)
    with pytest.raises(ValueError, match="child inventory"):
        migration.reconcile_m1(plan, snapshot, manifest)
    assert github.issues[2]["state"] == "open"
    assert len(github.writes) == count


def test_stale_pushed_plan_content_blocks_all_external_writes(environment):
    plan, snapshot, github = environment
    github.stale_reference = True
    with pytest.raises(ValueError, match="differ from the approved"):
        migration.apply(plan, snapshot, "a" * 40)
    assert github.writes == []


def test_cancelled_m1_child_does_not_count_as_accepted_completion(environment):
    plan, snapshot, github = environment
    github.issues[21]["state_reason"] = "not_planned"
    with pytest.raises(ValueError, match="not completed"):
        migration.apply(plan, snapshot, "a" * 40)
    assert github.issues[2]["state"] == "open"
    assert github.writes == []


@pytest.mark.parametrize("failure", ["before", "after"])
def test_uncertain_milestone_close_requires_confirmed_readback(environment, failure):
    plan, snapshot, github = environment
    github.fail_m1_close = failure
    with pytest.raises(RuntimeError, match="Milestone close response lost"):
        migration.apply(plan, snapshot, "a" * 40)
    with pytest.raises(ValueError, match="reconciliation is incomplete"):
        migration.verify(plan, snapshot)
    migration.apply(plan, snapshot, "a" * 40)
    assert github.milestones[2]["state"] == "closed"
    migration.verify(plan, snapshot)


@pytest.mark.parametrize("method,expected_calls", [("GET", 2), ("POST", 1)])
def test_only_transport_failed_reads_are_retried(monkeypatch, method, expected_calls):
    import subprocess

    import publish_plan

    calls = []

    def execute(command, **kwargs):
        calls.append(command)
        if len(calls) == 1:
            return subprocess.CompletedProcess(command, 1, "", "error connecting to api.github.com")
        return subprocess.CompletedProcess(command, 0, '{"ok":true}', "")

    monkeypatch.setattr(publish_plan.subprocess, "run", execute)
    monkeypatch.setattr(publish_plan.time, "sleep", lambda _: None)
    if method == "GET":
        assert publish_plan.api("read-only", method) == {"ok": True}
    else:
        with pytest.raises(RuntimeError, match="without automatic write retry"):
            publish_plan.api("uncertain-write", method, {"title": "approved"})
    assert len(calls) == expected_calls


def test_historical_initial_publisher_cannot_bypass_current_scope(monkeypatch):
    import publish_plan

    monkeypatch.setattr(sys, "argv", ["publish_plan.py", "--apply"])
    monkeypatch.setattr(publish_plan, "api", lambda *_: pytest.fail("Unexpected external call"))
    with pytest.raises(ValueError, match="Initial publication is historical"):
        publish_plan.main()
