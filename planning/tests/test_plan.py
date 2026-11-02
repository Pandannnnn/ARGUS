import copy
import importlib.util
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[2] / "scripts/validate_plan.py"
SPEC = importlib.util.spec_from_file_location("argus_plan_validation", PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_every_task_is_ordered_after_its_real_prerequisites():
    plan = MODULE.load_plan()
    order = MODULE.validate_plan(plan)
    position = {key: index for index, key in enumerate(order)}
    for item in plan["issues"]:
        assert all(position[dep] < position[item["id"]] for dep in item["dependencies"])


@pytest.mark.parametrize("failure", ["cycle", "unknown", "duplicate", "criteria"])
def test_invalid_publication_plan_is_rejected(failure):
    plan = copy.deepcopy(MODULE.load_plan())
    first = plan["issues"][0]
    if failure == "cycle":
        first["dependencies"] = [first["id"]]
    elif failure == "unknown":
        first["dependencies"] = ["M9-MISSING"]
    elif failure == "duplicate":
        plan["issues"].append(copy.deepcopy(first))
    else:
        first["acceptance_criteria"] = []
    with pytest.raises(ValueError):
        MODULE.validate_plan(plan)
