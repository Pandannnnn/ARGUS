"""Serialized fixtures and invariants for mission, execution and principal contracts."""

import json
from pathlib import Path

import pytest
from argus_contracts import (
    ALLOWED_TRANSITIONS,
    DEFAULT_SCOPES,
    TERMINAL_STATES,
    ApprovalRecord,
    ExecutionCommand,
    ExecutionEvent,
    ExecutionState,
    MissionEnvelope,
    MissionProposal,
    MissionRevision,
    Principal,
    PrincipalKind,
    RejectionResult,
    Scope,
    TaskPlan,
    authorization_hash,
    can_transition,
)
from pydantic import ValidationError

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "contracts"
MODELS = {
    "mission_proposal": MissionProposal,
    "mission_revision": MissionRevision,
    "approval_record": ApprovalRecord,
    "task_plan": TaskPlan,
    "execution_command": ExecutionCommand,
    "execution_event": ExecutionEvent,
    "principal": Principal,
    "rejection_result": RejectionResult,
}


def fixture_paths(kind: str) -> list[Path]:
    paths = sorted((FIXTURES / kind).glob("*.json"))
    assert paths, f"no {kind} fixtures found"
    return paths


def model_for(path: Path):
    return MODELS[path.stem.split("__", 1)[0]]


def load(name: str) -> dict:
    return json.loads((FIXTURES / "valid" / f"{name}.json").read_text())


@pytest.mark.parametrize("path", fixture_paths("valid"), ids=lambda p: p.stem)
def test_valid_fixture_round_trips(path: Path):
    model = model_for(path)
    parsed = model.model_validate_json(path.read_text())
    assert model.model_validate_json(parsed.model_dump_json()) == parsed


# Each invalid fixture must fail for its intended reason, not incidentally.
EXPECTED_REJECTIONS = {
    "approval_record__malformed_hash": "should match pattern",
    "approval_record__unsupported_version": "Input should be 1",
    "execution_command__expires_before_issue": "expires_at must be after issued_at",
    "execution_command__plan_authorization_mismatch": "bound to a different authorization",
    "execution_command__plan_for_other_uav": "assigned to a different UAV",
    "execution_event__failed_without_reason": "failure_reason is required",
    "execution_event__missing_simulation_time": "require a simulation timestamp",
    "execution_event__producer_mismatch": "producer_id must be the reporting UAV",
    "execution_event__reports_queued": "cannot report state 'queued'",
    "execution_event__reports_uncertain": "cannot report state 'uncertain'",
    "mission_proposal__approval_claim": "Extra inputs are not permitted",
    "mission_proposal__execution_id": "Extra inputs are not permitted",
    "mission_proposal__human_actor_claim": "Extra inputs are not permitted",
    "mission_proposal__malformed_uav_id": "should match pattern",
    "mission_proposal__missing_timestamp": "Field required",
    "mission_proposal__naive_timestamp": "timezone info",
    "mission_proposal__no_source_reports": "at least 1 item",
    "mission_revision__degenerate_zone": "non-zero area",
    "mission_revision__duplicate_uav": "values must be unique",
    "mission_revision__hash_mismatch": "does not match the envelope content",
    "mission_revision__inverted_altitude_limits": "must not exceed max_altitude_m",
    "mission_revision__malformed_mission_id": "valid UUID",
    "mission_revision__missing_schema_version": "Field required",
    "mission_revision__missing_zone_frame": "Field required",
    "mission_revision__unsupported_frame": "Input should be 'mission_enu'",
    "mission_revision__unsupported_version": "Input should be 1",
    "principal__agent_with_abort": "cannot hold: execution:abort",
    "principal__agent_with_approve": "cannot hold: mission:approve",
    "principal__executor_without_uav": "uav_id is required",
    "principal__operator_with_uav": "uav_id is required",
    "rejection_result__unknown_reason": "Input should be 'malformed'",
    "task_plan__missing_authorization_hash": "Field required",
    "task_plan__nil_plan_id": "UUID version 4 expected",
    "task_plan__waypoint_missing_frame": "Field required",
}


@pytest.mark.parametrize("path", fixture_paths("invalid"), ids=lambda p: p.stem)
def test_invalid_fixture_is_rejected_for_its_reason(path: Path):
    with pytest.raises(ValidationError) as rejected:
        model_for(path).model_validate_json(path.read_text())
    assert EXPECTED_REJECTIONS[path.stem] in str(rejected.value)


def test_every_invalid_fixture_declares_its_reason():
    assert set(EXPECTED_REJECTIONS) == {p.stem for p in fixture_paths("invalid")}


def test_every_contract_model_has_valid_and_invalid_fixtures():
    for kind in ("valid", "invalid"):
        covered = {p.stem.split("__", 1)[0] for p in fixture_paths(kind)}
        assert covered == set(MODELS), kind


def test_authorization_hash_is_canonical_and_content_sensitive():
    envelope = load("mission_revision__zone_survey")["envelope"]
    base = authorization_hash(MissionEnvelope.model_validate(envelope))

    reordered = dict(reversed(list(envelope.items())))
    assert authorization_hash(MissionEnvelope.model_validate(reordered)) == base

    widened = {**envelope, "limits": {**envelope["limits"], "max_altitude_m": 11}}
    assert authorization_hash(MissionEnvelope.model_validate(widened)) != base


def test_set_valued_authorization_fields_hash_independently_of_order():
    envelope = load("mission_revision__zone_survey")["envelope"]
    two = {**envelope, "uav_ids": ["uav-2", "uav-1"]}
    same = {**envelope, "uav_ids": ["uav-1", "uav-2"]}
    assert authorization_hash(MissionEnvelope.model_validate(two)) == authorization_hash(
        MissionEnvelope.model_validate(same)
    )


def test_proposal_carries_no_authority_or_execution_identity():
    fields = set(MissionProposal.model_fields)
    authority = {"approved", "approval_id", "actor", "operator_principal_id", "revision"}
    execution = {"execution_id", "authorization_hash", "plan_id"}
    assert fields.isdisjoint(authority | execution)


def test_proposal_approval_and_execution_identities_are_distinct_fields():
    revision = MissionRevision.model_validate(load("mission_revision__zone_survey"))
    approval = ApprovalRecord.model_validate(load("approval_record__zone_survey"))
    command = ExecutionCommand.model_validate(load("execution_command__box_route"))
    proposal = MissionProposal.model_validate(load("mission_proposal__zone_survey"))

    assert approval.mission_id == revision.mission_id == command.mission_id
    assert approval.authorization_hash == revision.authorization_hash == command.authorization_hash
    ids = {proposal.proposal_id, approval.approval_id, command.execution_id, revision.mission_id}
    assert len(ids) == 4


def test_receipt_start_and_terminal_states_are_distinct():
    states = {s.value for s in ExecutionState}
    assert {"received", "started", "completed", "failed", "aborted", "uncertain"} <= states
    assert TERMINAL_STATES == {
        ExecutionState.COMPLETED,
        ExecutionState.FAILED,
        ExecutionState.ABORTED,
    }


@pytest.mark.parametrize(
    ("current", "target", "allowed"),
    [
        ("queued", "received", True),
        ("queued", "started", False),
        ("received", "started", True),
        ("received", "completed", False),
        ("started", "completed", True),
        ("started", "uncertain", True),
        ("uncertain", "completed", True),
        ("uncertain", "queued", False),
        ("completed", "started", False),
        ("aborted", "started", False),
        ("failed", "uncertain", False),
    ],
)
def test_execution_transitions(current, target, allowed):
    assert can_transition(ExecutionState(current), ExecutionState(target)) is allowed


def test_terminal_states_have_no_exits_and_queued_is_never_reentered():
    for state in TERMINAL_STATES:
        assert ALLOWED_TRANSITIONS[state] == frozenset()
    for targets in ALLOWED_TRANSITIONS.values():
        assert ExecutionState.QUEUED not in targets


def test_only_operators_may_approve_or_abort():
    for kind, scopes in DEFAULT_SCOPES.items():
        holds = {Scope.MISSION_APPROVE, Scope.EXECUTION_ABORT} & scopes
        assert bool(holds) is (kind is PrincipalKind.OPERATOR)
    assert Scope.EXECUTION_CLAIM in DEFAULT_SCOPES[PrincipalKind.EXECUTOR]
