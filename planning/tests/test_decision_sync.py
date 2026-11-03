import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("argus_decision_sync", SCRIPTS / "sync_decisions.py")
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_amendment_preserves_checked_acceptance_and_sends_only_title_body():
    original = {"title": "Original", "body": "- [ ] Flight evidence retained\n"}
    desired = {"title": "Amended", "body": "- [ ] Flight evidence retained\nADR reference\n"}
    live = {
        "number": 7,
        "title": "Original",
        "body": "- [x] Flight evidence retained\n",
        "state": "closed",
        "labels": ["status:verified"],
    }

    result = MODULE.replacement(live, original, desired)

    assert result == {
        "title": "Amended",
        "body": "- [x] Flight evidence retained\nADR reference\n",
    }
    assert live["state"] == "closed"
    assert MODULE.replacement({**live, **result}, original, desired) == result


@pytest.mark.parametrize("field", ["title", "body"])
def test_amendment_refuses_to_overwrite_later_human_changes(field):
    original = {"title": "Original", "body": "Approved scope\n"}
    desired = {"title": "Amended", "body": "Approved scope\nADR reference\n"}
    live = {"number": 8, **original, field: "A later owner amendment"}

    with pytest.raises(ValueError, match="later .* edit"):
        MODULE.replacement(live, original, desired)


def test_completed_criterion_cannot_disappear_during_amendment():
    original = {"title": "Original", "body": "- [ ] Route and landing proved\n"}
    desired = {"title": "Original", "body": "- [ ] Weaker acceptance\n"}
    live = {"number": 7, **original, "body": "- [X] Route and landing proved\n"}

    with pytest.raises(ValueError, match="completed criterion changed"):
        MODULE.replacement(live, original, desired)
