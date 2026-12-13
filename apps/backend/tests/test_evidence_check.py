"""Offline checker guards, failure accounting and annotation leakage invariants."""

import importlib.util
import json
from pathlib import Path

import pytest
from argus_backend.features.evidence.check import (
    CheckerInput,
    check_pair,
    comparability,
    request_body,
)
from argus_backend.integrations.openclaw import ProviderError

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "fixtures/research/rq1-development"
SPEC = importlib.util.spec_from_file_location("rq1", ROOT / "experiments/evidence/rq1.py")
rq1 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rq1)
ROWS = rq1.load_cases(DATA / "inputs/cases.jsonl")
FAMILIES = json.loads((DATA / "evaluation/families.json").read_text())["cases"]
BY_INDEX = {FAMILIES[r["case_id"]]["construction_index"]: r for r in ROWS}


class Client:
    model = "fixed-test-model"

    def __init__(self, label="supports", reference=None, error=False):
        self.label, self.reference, self.error = label, reference, error
        self.calls = []

    def respond(self, body, timeout_s):
        self.calls.append(body)
        if self.error:
            raise ProviderError("timeout", "test failure")
        inputs = json.loads(body["input"][0]["content"])
        return {
            "model": "test-reported",
            "usage": {"total_tokens": 5},
            "output": [
                {
                    "type": "function_call",
                    "name": "record_evidence_relation",
                    "arguments": json.dumps(
                        {
                            "label": self.label,
                            "evidence_ids": [
                                self.reference or inputs["inspection"]["inspection_id"]
                            ],
                            "justification": "Test semantic answer",
                            "uncertainty_reasons": [],
                        }
                    ),
                }
            ],
        }


@pytest.mark.parametrize("index", range(21, 31))
def test_unresolved_guards_never_call_or_accept_model_override(index):
    client = Client("supports")
    result = check_pair(
        CheckerInput.model_validate(BY_INDEX[index]["inputs"]), client, synthetic_development=True
    )
    assert not client.calls
    assert result["status"] == "guarded" and result["label"] == "insufficient"


@pytest.mark.parametrize("index", [1, 3, 12, 14, 17])
def test_positive_bounds_do_not_require_total_coverage(index):
    checks = comparability(
        CheckerInput.model_validate(BY_INDEX[index]["inputs"]), synthetic_development=True
    )
    assert all(c.status == "passed" for c in checks)


def test_synthetic_input_requires_explicit_development_opt_in():
    checks = comparability(CheckerInput.model_validate(BY_INDEX[1]["inputs"]))
    assert next(c for c in checks if c.name == "input_domain").status == "unresolved"


def test_valid_semantic_output_preserves_raw_response_and_metadata():
    result = check_pair(
        CheckerInput.model_validate(BY_INDEX[1]["inputs"]), Client(), synthetic_development=True
    )
    assert result["status"] == "model_assessed" and result["label"] == "supports"
    assert result["attempts"][0]["response"]["usage"]["total_tokens"] == 5
    assert result["relation"]["evidence_ids"]


@pytest.mark.parametrize("client", [Client(reference="invented"), Client(error=True)])
def test_failures_are_bounded_retained_and_not_absence(client):
    result = check_pair(
        CheckerInput.model_validate(BY_INDEX[1]["inputs"]), client, synthetic_development=True
    )
    assert len(result["attempts"]) == len(client.calls) == 2
    assert result["status"] == "failed" and result["label"] is None
    assert all(a["error_kind"] for a in result["attempts"])


def test_model_request_never_contains_oracle_or_case_family():
    for row in ROWS:
        body = json.dumps(request_body(CheckerInput.model_validate(row["inputs"])))
        assert row["case_id"] not in body and FAMILIES[row["case_id"]]["family_id"] not in body
        assert all(
            key not in body for key in ["expected_label", "construction_index", "review_status"]
        )


def test_scorer_includes_failed_predictions_in_recall_denominator():
    labels = {"a": "supports", "b": "contradicts", "c": "insufficient"}
    results = {
        "a": dict(
            status="model_assessed",
            label="supports",
            reference_correct=True,
            attempts=[dict(elapsed_s=1)],
        ),
        "b": dict(
            status="failed", label=None, reference_correct=False, attempts=[dict(elapsed_s=2)]
        ),
        "c": dict(status="guarded", label="insufficient", reference_correct=True, attempts=[]),
    }
    score = rq1.score(labels, results)
    assert score["macro_f1"] == pytest.approx(2 / 3)
    assert score["confusion_matrix"]["contradicts"]["failed"] == 1
    assert score["model_reference_correct_rate"] == 0.5
    assert score["statuses"] == dict(guarded=1, model_assessed=1, failed=1)
    with pytest.raises(ValueError, match="every labelled case"):
        rq1.score(labels, {"a": results["a"]})


def test_blinded_export_is_blank_and_import_requires_actual_complete_review(tmp_path):
    out = tmp_path / "review"
    rq1.export_review(DATA / "inputs/cases.jsonl", out)
    assert "supports" not in (out / "annotations.csv").read_text()
    with pytest.raises(ValueError, match="valid label"):
        rq1.import_labels(
            DATA / "inputs/cases.jsonl", out, "annotator", True, tmp_path / "labels.json"
        )
    assert not (tmp_path / "labels.json").exists()


def test_development_families_and_all_three_expected_labels_are_explicit():
    labels = json.loads((DATA / "evaluation/provisional-labels.json").read_text())
    assert labels["independent_review"] is False
    assert len(ROWS) == 30 and len(set(FAMILIES)) == 30
    assert set(labels["labels"].values()) == set(rq1.LABELS)
    assert set(labels["labels"]) == {row["case_id"] for row in ROWS} == set(FAMILIES)


def test_multicapture_count_without_distinctness_remains_unresolved():
    data = json.loads(json.dumps(BY_INDEX[4]["inputs"]))
    extra = dict(data["inspection"]["captures"][0], capture_id="another-capture")
    data["inspection"]["captures"].append(extra)
    result = check_pair(CheckerInput.model_validate(data), Client(), synthetic_development=True)
    assert result["status"] == "guarded" and result["label"] == "insufficient"
    assert "distinct_count_view" in result["relation"]["uncertainty_reasons"]


@pytest.mark.parametrize(
    "index,forbidden", [(14, "supports"), (12, "supports"), (1, "contradicts"), (3, "contradicts")]
)
def test_partial_positive_evidence_cannot_override_directional_use_limits(index, forbidden):
    result = check_pair(
        CheckerInput.model_validate(BY_INDEX[index]["inputs"]),
        Client(forbidden),
        synthetic_development=True,
    )
    assert result["status"] == "failed" and result["label"] is None
    assert all(a["error_kind"] == "invalid_output" for a in result["attempts"])
    assert result["attempts"][0]["response"]  # raw forbidden output remains auditable


def test_shared_report_ancestor_cannot_be_renamed_into_independent_evidence():
    data = json.loads(json.dumps(BY_INDEX[1]["inputs"]))
    for key in ("claim", "inspection"):
        data[key]["lineage"].update(derived_from_ids=["common-report"], independence="dependent")
    result = check_pair(CheckerInput.model_validate(data), Client(), synthetic_development=True)
    assert result["status"] == "guarded" and "lineage" in result["relation"]["uncertainty_reasons"]


def test_unknown_lineage_is_retained_without_claiming_independent_corroboration():
    result = check_pair(
        CheckerInput.model_validate(BY_INDEX[1]["inputs"]), Client(), synthetic_development=True
    )
    assert "lineage_independence_unknown" in result["relation"]["uncertainty_reasons"]


def test_capture_event_mismatch_cannot_pass_temporal_comparability():
    data = json.loads(json.dumps(BY_INDEX[1]["inputs"]))
    data["inspection"]["captures"][0]["capture_time_ns"] = 20
    data["inspection"]["available_at_ns"] = 30
    result = check_pair(CheckerInput.model_validate(data), Client(), synthetic_development=True)
    assert (
        result["status"] == "guarded"
        and "capture_time" in result["relation"]["uncertainty_reasons"]
    )


def test_invalid_attempts_are_counted_even_after_successful_retry():
    result = dict(
        status="model_assessed",
        label="supports",
        reference_correct=True,
        attempts=[
            dict(elapsed_s=1, error_kind="invalid_output"),
            dict(elapsed_s=1, error_kind=None),
        ],
    )
    report = rq1.score({"a": "supports"}, {"a": result})
    assert (
        report["invalid_attempts"] == report["invalid_output_cases"] == report["retried_cases"] == 1
    )
    assert report["statuses"]["failed"] == 0


def test_unreviewed_scoring_is_rejected_without_explicit_provisional_opt_in(tmp_path):
    with pytest.raises(ValueError, match="lack independent human review"):
        rq1.score_run(
            DATA / "inputs/cases.jsonl",
            DATA / "evaluation/provisional-labels.json",
            tmp_path,
            False,
        )


def test_complete_annotation_import_is_bound_to_the_reviewed_input_hash(tmp_path):
    import csv

    review = tmp_path / "review"
    rq1.export_review(DATA / "inputs/cases.jsonl", review)
    with (review / "annotations.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["case_id", "label", "rationale"])
        writer.writeheader()
        writer.writerows(
            dict(
                case_id=r["case_id"],
                label="insufficient",
                rationale="Test annotation, not a real human review",
            )
            for r in ROWS
        )
    output = tmp_path / "labels.json"
    rq1.import_labels(DATA / "inputs/cases.jsonl", review, "test-only", True, output)
    labels = json.loads(output.read_text())
    assert labels["cases_sha256"] == rq1.digest((DATA / "inputs/cases.jsonl").read_bytes())
    assert len(labels["labels"]) == 30 and len(labels["rationales"]) == 30
    assert labels["annotator_id"] == "test-only"
