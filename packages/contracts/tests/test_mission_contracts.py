"""Serialized fixtures and invariants for mission, execution and principal contracts."""

import hashlib
import json
import struct
from pathlib import Path

import pytest
from argus_contracts import (
    ALLOWED_TRANSITIONS,
    PERMITTED_SCOPES,
    TERMINAL_STATES,
    ApprovalRecord,
    CompiledRoute,
    ExecutionCommand,
    ExecutionEvent,
    ExecutionState,
    MissionEnvelope,
    MissionProposal,
    MissionRevision,
    Position,
    Principal,
    PrincipalKind,
    RejectionResult,
    Scope,
    SurveyRequest,
    TaskPlan,
    authorization_hash,
    can_transition,
    canonical_json,
    route_hash,
)
from argus_contracts.common import _canonical, unique_sorted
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
    "execution_event__missing_schema_version": "metadata.schema_version\n  Field required",
    "execution_event__missing_simulation_time": "require a simulation timestamp",
    "execution_event__nil_event_id": "UUID version 4 expected",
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
    "mission_proposal__unknown_survey_pattern": "Input should be 'lawnmower'",
    "mission_revision__degenerate_zone": "non-zero area",
    "mission_revision__hash_mismatch": "does not match the envelope content",
    "mission_revision__inverted_altitude_limits": "must not exceed max_altitude_m",
    "mission_revision__malformed_mission_id": "valid UUID",
    "mission_revision__multiple_uavs": "at most 1 item",
    "mission_revision__missing_revision_id": "revision_id\n  Field required",
    "mission_revision__missing_schema_version": "schema_version\n  Field required",
    "mission_revision__missing_zone_frame": "Field required",
    "mission_revision__self_intersecting_zone": "zone polygon must be simple",
    "mission_revision__survey_without_landmark": "landmark\n  Field required",
    "mission_revision__unsupported_frame": "Input should be 'mission_enu'",
    "mission_revision__unsupported_version": "Input should be 1",
    "principal__agent_with_abort": "cannot hold: execution:abort",
    "principal__agent_with_approve": "cannot hold: mission:approve",
    "principal__executor_without_uav": "uav_id is required",
    "principal__operator_with_uav": "uav_id is required",
    "rejection_result__stale_without_revisions": "require expected and actual revisions",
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


@pytest.mark.parametrize(
    "path",
    [p for p in fixture_paths("invalid") if p.stem.startswith("mission_revision__")],
    ids=lambda p: p.stem,
)
def test_invalid_revisions_carry_their_own_envelope_hash(path: Path):
    """Only the hash-mismatch case may fail on the hash, so a hash-first consumer agrees."""

    fixture = json.loads(path.read_text())
    envelope_hash = "sha256:" + hashlib.sha256(_canonical(fixture["envelope"]).encode()).hexdigest()
    matches = fixture["authorization_hash"] == envelope_hash
    assert matches is (path.stem != "mission_revision__hash_mismatch")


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


def test_authorization_hash_ignores_integral_float_spelling():
    envelope = load("mission_revision__zone_survey")["envelope"]
    as_float = {**envelope, "limits": {**envelope["limits"], "max_altitude_m": 10.0}}
    assert envelope["limits"]["max_altitude_m"] == 10
    assert authorization_hash(MissionEnvelope.model_validate(as_float)) == authorization_hash(
        MissionEnvelope.model_validate(envelope)
    )


def test_set_valued_fields_are_sorted_and_reject_duplicates():
    assert unique_sorted(("uav-2", "uav-1")) == ("uav-1", "uav-2")
    with pytest.raises(ValueError, match="unique"):
        unique_sorted(("uav-1", "uav-1"))


# RFC 8785 appendix B number vectors (IEEE 754 bit patterns → ECMAScript text).
@pytest.mark.parametrize(
    ("bits", "text"),
    [
        ("0000000000000000", "0"),
        ("8000000000000000", "0"),
        ("0000000000000001", "5e-324"),
        ("8000000000000001", "-5e-324"),
        ("7fefffffffffffff", "1.7976931348623157e+308"),
        ("4340000000000000", "9007199254740992"),
        ("4430000000000000", "295147905179352830000"),
        ("44b52d02c7e14af5", "9.999999999999997e+22"),
        ("44b52d02c7e14af6", "1e+23"),
        ("444b1ae4d6e2ef50", "1e+21"),
        ("444b1ae4d6e2ef4f", "999999999999999900000"),
        ("3eb0c6f7a0b5ed8c", "9.999999999999997e-7"),
        ("3eb0c6f7a0b5ed8d", "0.000001"),
        ("41b3de4355555554", "333333333.33333325"),
        ("becbf647612f3696", "-0.0000033333333333333333"),
        ("43143ff3c1cb0959", "1424953923781206.2"),
    ],
)
def test_canonical_numbers_follow_rfc_8785(bits, text):
    (value,) = struct.unpack(">d", bytes.fromhex(bits))
    position = Position(frame_id="mission_enu", east_m=value, north_m=0, up_m=0)
    assert canonical_json(position) == (
        f'{{"east_m":{text},"frame_id":"mission_enu","north_m":0,"up_m":0}}'.encode()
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
    ids = {
        proposal.proposal_id,
        approval.approval_id,
        command.execution_id,
        revision.mission_id,
        revision.revision_id,
        command.plan.plan_id,
    }
    assert len(ids) == 6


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
    for kind, scopes in PERMITTED_SCOPES.items():
        holds = {Scope.MISSION_APPROVE, Scope.EXECUTION_ABORT} & scopes
        assert bool(holds) is (kind is PrincipalKind.OPERATOR)
    assert Scope.EXECUTION_CLAIM in PERMITTED_SCOPES[PrincipalKind.EXECUTOR]


# --- survey patterns (MIS-PAT01) ---------------------------------------------------------------


def test_fields_added_for_survey_patterns_leave_earlier_hashes_unchanged():
    """Content without a survey serializes exactly as before, so its hashes still verify."""

    revision = MissionRevision.model_validate(load("mission_revision__zone_survey"))
    assert "survey" not in revision.envelope.model_dump(mode="json")
    assert revision.authorization_hash == (
        "sha256:2e130f38857dd83ae602890b96a71d34cee833ba615f7e6ac124a703f1609011"
    )
    proposal = MissionProposal.model_validate(load("mission_proposal__zone_survey"))
    assert "survey" not in proposal.model_dump(mode="json")


def test_the_survey_selection_is_part_of_what_approval_binds():
    with_survey = MissionRevision.model_validate(load("mission_revision__sector_search"))
    envelope = with_survey.envelope
    assert envelope.survey.pattern == "sector_search"
    assert envelope.survey.landmark.position_m == (10, 14)
    without = envelope.model_copy(update={"survey": None})
    wider = envelope.model_copy(
        update={"survey": envelope.survey.model_copy(update={"radius_m": 5})}
    )
    hashes = {authorization_hash(e) for e in (envelope, without, wider)}
    assert len(hashes) == 3


def test_a_survey_request_names_catalog_references_and_drops_absent_settings():
    request = SurveyRequest(pattern="expanding_square", landmark_id="school", max_legs=6)
    assert request.model_dump(mode="json") == {
        "pattern": "expanding_square",
        "landmark_id": "school",
        "max_legs": 6,
    }
    for bad in (
        {"pattern": "sector_search", "landmark_id": "School!"},
        {"pattern": "sector_search", "radius_m": -1},
        {"pattern": "expanding_square", "max_legs": 0},
        {"pattern": "sector_search", "waypoints": [[0, 0]]},
    ):
        with pytest.raises(ValidationError):
            SurveyRequest.model_validate(bad)


def test_a_compiled_route_states_the_pattern_of_its_survey():
    revision = MissionRevision.model_validate(load("mission_revision__sector_search"))
    route = {
        "schema_version": 1,
        "generator_version": "sector_search/1",
        "pattern": "sector_search",
        "survey": revision.envelope.survey.model_dump(mode="json"),
        "zone_id": "demo-zone-a",
        "zone_digest": "sha256:" + "a" * 64,
        "altitude_m": 5,
        "cruise_speed_m_s": 2,
        "edge_margin_m": 2,
        "waypoints": [
            {"position": {"frame_id": "mission_enu", "east_m": 0, "north_m": 0, "up_m": 5}}
        ],
        "length_m": 0,
        "estimated_duration_sim_s": 12,
    }
    parsed = CompiledRoute.model_validate(route)
    assert parsed.track_spacing_m is None
    assert "track_spacing_m" not in parsed.model_dump(mode="json")
    assert route_hash(CompiledRoute.model_validate_json(parsed.model_dump_json())) == route_hash(
        parsed
    )
    with pytest.raises(ValidationError, match="does not match the survey"):
        CompiledRoute.model_validate(route | {"pattern": "lawnmower"})
    with pytest.raises(ValidationError, match="does not match the survey"):
        CompiledRoute.model_validate(route | {"survey": None})
