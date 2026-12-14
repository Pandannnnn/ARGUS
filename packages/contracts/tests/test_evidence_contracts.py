"""EVD-CON: preserve uncertainty, reject intrinsic contradictions, separate oracles."""

import importlib.util
import json
from pathlib import Path

import pytest
from argus_contracts.evidence import (
    EVIDENCE_CONTRACT_MODELS,
    AtomicClaim,
    ClaimAssessment,
    EvidenceRelation,
    SiteInspection,
)
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "fixtures/contracts/evidence"
MODELS = dict(
    zip(
        ("atomic_claim", "site_inspection", "evidence_relation", "claim_assessment"),
        EVIDENCE_CONTRACT_MODELS,
        strict=True,
    )
)
ORACLE = json.loads((FIXTURES / "evaluation/expected.json").read_text())


@pytest.mark.parametrize("path", sorted((FIXTURES / "valid").glob("*.json")), ids=lambda p: p.stem)
def test_valid_round_trip(path):
    model = MODELS[path.stem.split("__")[0]]
    record = model.model_validate_json(path.read_text())
    assert model.model_validate_json(record.model_dump_json()) == record
    with pytest.raises(ValidationError, match="frozen"):
        record.schema_version = 2


@pytest.mark.parametrize(
    "path", sorted((FIXTURES / "invalid").glob("*.json")), ids=lambda p: p.stem
)
def test_invalid_intended_reason(path):
    with pytest.raises(ValidationError) as exc:
        MODELS[path.stem.split("__")[0]].model_validate_json(path.read_text())
    assert ORACLE["invalid_rejections"][path.stem] in str(exc.value)


def test_fixture_coverage_and_oracle_separation():
    assert set(ORACLE["invalid_rejections"]) == {
        p.stem for p in (FIXTURES / "invalid").glob("*.json")
    }
    for kind in ("valid", "invalid"):
        assert {p.stem.split("__")[0] for p in (FIXTURES / kind).glob("*.json")} == set(MODELS)
    for model in EVIDENCE_CONTRACT_MODELS:
        assert "expected_label" not in model.model_fields


def test_failed_inspection_and_no_detection_are_distinct():
    empty = SiteInspection.model_validate_json(
        (FIXTURES / "valid/site_inspection__no_detection.json").read_text()
    )
    failed = SiteInspection.model_validate_json(
        (FIXTURES / "valid/site_inspection__failed.json").read_text()
    )
    assert empty.visible_count == 0 and empty.count_scope == "minimum"
    assert failed.visible_count is None and failed.count_scope == "unknown"
    assert failed.uncertainty_reasons


def test_assessment_keeps_both_sides_and_predecessor():
    record = ClaimAssessment.model_validate_json(
        (FIXTURES / "valid/claim_assessment__disputed_revision.json").read_text()
    )
    assert record.state == "disputed" and record.supporting and record.contradicting
    assert record.predecessor_version == 1
    assert record.insufficient  # incomplete evidence is not erased by conflict


def test_schema_drift():
    spec = importlib.util.spec_from_file_location(
        "export_evidence", ROOT / "scripts/export_contract_schemas.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for model in EVIDENCE_CONTRACT_MODELS:
        assert (
            module.OUT / f"{module.schema_name(model)}.schema.json"
        ).read_text() == module.render(model)


@pytest.mark.parametrize("model", [AtomicClaim, SiteInspection, EvidenceRelation, ClaimAssessment])
def test_expected_answer_is_not_an_operational_field(model):
    name = next(name for name, cls in MODELS.items() if cls is model)
    data = json.loads((FIXTURES / f"valid/{name}__base.json").read_text())
    data["expected_label"] = "supports"
    with pytest.raises(ValidationError, match="Extra inputs"):
        model.model_validate(data)


def test_explicit_family_manifest_covers_all_examples():
    manifest = json.loads((FIXTURES / "evaluation/families.json").read_text())["examples"]
    paths = [*(FIXTURES / "valid").glob("*.json"), *(FIXTURES / "invalid").glob("*.json")]
    assert set(manifest) == {str(p.relative_to(FIXTURES)) for p in paths}
    assert {v["family_id"] for v in manifest.values()} == {"controlled-school-a"}


def test_cutoff_precedes_assessment_publication():
    data = json.loads((FIXTURES / "valid/claim_assessment__base.json").read_text())
    record = ClaimAssessment.model_validate(data)
    assert record.evidence_cutoff_ns < record.available_at_ns


def test_missing_model_metadata_retains_unqualified_count():
    record = SiteInspection.model_validate_json(
        (FIXTURES / "valid/site_inspection__missing_provenance.json").read_text()
    )
    assert record.visible_count == 2 and record.qualification == "unknown"
