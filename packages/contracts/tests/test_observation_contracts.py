"""M2-OBS01 (#84): observation, pose-history and annotation contracts.

Fixtures live in fixtures/contracts/observations/{valid,invalid}/, named <model>__<case>.json.
"""

import importlib.util
import json
from pathlib import Path

import pytest
from argus_contracts.observations import (
    OBSERVATION_CONTRACT_MODELS,
    CapturePoseRef,
    CropCapture,
    EstimatorCapabilities,
    EstimatorDeclaration,
    EstimatorMeasurement,
    Observation,
    ObservationEstimate,
    PoseRevisionBatch,
    PoseSample,
    Quaternion,
    SemanticAnnotation,
    SessionEvent,
    SessionRef,
    Transform,
)
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "fixtures" / "contracts" / "observations"
MODELS = {
    "estimator_declaration": EstimatorDeclaration,
    "pose_sample": PoseSample,
    "pose_revision_batch": PoseRevisionBatch,
    "session_event": SessionEvent,
    "estimator_measurement": EstimatorMeasurement,
    "observation": Observation,
    "observation_estimate": ObservationEstimate,
    "crop_capture": CropCapture,
    "semantic_annotation": SemanticAnnotation,
}

# Each invalid fixture must fail for its intended reason, not incidentally.
EXPECTED_REJECTIONS = {
    "crop_capture__unknown_selection": "Input should be 'first_sighting'",
    "estimator_declaration__batches_without_history": 'correction_batches is "none" exactly',
    "estimator_declaration__wrong_producer": "producer_id must name the UAV",
    "estimator_measurement__negative_queue": "greater than or equal to 0",
    "observation_estimate__available_before_capture": "cannot be available before its capture",
    "observation_estimate__resolved_without_pose": "names its capture pose",
    "observation_estimate__unknown_reason": "Input should be 'pose_not_yet_available'",
    "observation_estimate__unresolved_with_position": "has an unresolved_reason and no position",
    "observation__box_outside_image": "must lie inside the image",
    "observation__depth_half_missing": "both present or both unavailable",
    "observation__depth_without_right_image": "depth needs the right image",
    "observation__non_optical_camera": "must be an optical frame",
    "observation__pose_from_other_capture": "for this observation's capture time",
    "pose_revision_batch__anchor_culled_in_same_batch": "anchor culled in the same batch",
    "pose_revision_batch__anchored_on_itself": "cannot be anchored on itself",
    "pose_revision_batch__complete_with_predecessor": "has no predecessor",
    "pose_revision_batch__corrected_and_culled": "both corrected and culled",
    "pose_revision_batch__correction_before_capture": "before the capture it corrects",
    "pose_revision_batch__duplicate_pose": "only once per batch",
    "pose_revision_batch__empty": "must correct poses or cull anchors",
    "pose_revision_batch__incremental_without_predecessor": "must name its predecessor_revision",
    "pose_revision_batch__predecessor_not_lower": "must be lower than revision",
    "pose_revision_batch__reconstructed_without_anchor": "anchor_sequence is required",
    "pose_sample__available_before_capture": "cannot be available before its capture",
    "pose_sample__lost_tracking": "is a session event, not a pose sample",
    "pose_sample__missing_simulation_time": "require a simulation timestamp",
    "pose_sample__ned_frame": "converted at the adapter boundary",
    "pose_sample__non_unit_quaternion": "quaternion must be unit length",
    "pose_sample__zero_covariance": "all-zero covariance is fabricated",
    "semantic_annotation__completed_without_output": "keeps its raw_output",
    "semantic_annotation__skipped_with_output": "only completed or failed annotations carry",
    "semantic_annotation__failed_without_reason": "reason is required",
    "session_event__rebase_without_transform": "rebase transform is required",
    "session_event__reset_without_previous": "previous_session_id is required",
}


def fixture_paths(kind: str) -> list[Path]:
    paths = sorted((FIXTURES / kind).glob("*.json"))
    assert paths, f"no {kind} fixtures found"
    return paths


def model_for(path: Path):
    return MODELS[path.stem.split("__", 1)[0]]


@pytest.mark.parametrize("path", fixture_paths("valid"), ids=lambda p: p.stem)
def test_valid_fixture_round_trips(path: Path):
    model = model_for(path)
    parsed = model.model_validate_json(path.read_text())
    assert model.model_validate_json(parsed.model_dump_json()) == parsed


@pytest.mark.parametrize("path", fixture_paths("invalid"), ids=lambda p: p.stem)
def test_invalid_fixture_is_rejected_for_its_reason(path: Path):
    with pytest.raises(ValidationError) as rejected:
        model_for(path).model_validate_json(path.read_text())
    assert EXPECTED_REJECTIONS[path.stem] in str(rejected.value)


def test_every_invalid_fixture_declares_its_reason():
    assert set(EXPECTED_REJECTIONS) == {p.stem for p in fixture_paths("invalid")}


def test_every_observation_model_has_valid_and_invalid_fixtures():
    assert set(MODELS.values()) == set(OBSERVATION_CONTRACT_MODELS)
    for kind in ("valid", "invalid"):
        assert {p.stem.split("__", 1)[0] for p in fixture_paths(kind)} == set(MODELS), kind


def test_committed_json_schemas_match_the_models():
    spec = importlib.util.spec_from_file_location(
        "export_contract_schemas", ROOT / "scripts" / "export_contract_schemas.py"
    )
    assert spec is not None and spec.loader is not None
    export = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(export)
    for model in OBSERVATION_CONTRACT_MODELS:
        path = export.OUT / f"{export.schema_name(model)}.schema.json"
        assert path.read_text() == export.render(model), (
            f"{path.name} is stale; run scripts/export_contract_schemas.py"
        )


def test_historical_corrections_decide_primary_admission():
    declared = dict(keyframes="native", loop_closure="native", covariance="unavailable")
    assert EstimatorCapabilities(
        historical_corrections="adapter_derived", **declared
    ).primary_admissible
    assert not EstimatorCapabilities(
        historical_corrections="unavailable", **declared
    ).primary_admissible


def test_a_capture_pose_knows_its_session():
    ref = CapturePoseRef.model_validate(
        json.loads((FIXTURES / "valid" / "pose_sample__tracking.json").read_text())["capture_pose"]
    )
    assert ref.session() == SessionRef(
        uav_id=ref.uav_id,
        estimator_instance_id=ref.estimator_instance_id,
        map_session_id=ref.map_session_id,
    )


def test_quaternions_allow_float_rounding_but_not_unnormalized_values():
    Quaternion(x=0.0, y=0.0, z=0.7071068, w=0.7071068)
    with pytest.raises(ValidationError, match="unit length"):
        Quaternion(x=0.0, y=0.0, z=0.0, w=1.01)


def _transform(parent: str, child: str) -> Transform:
    rotation = {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}
    origin = {"x": 0.0, "y": 0.0, "z": 0.0}
    return Transform(
        parent_frame=parent, child_frame=child, translation_m=origin, rotation_xyzw=rotation
    )


@pytest.mark.parametrize("frame", ["uav_1/aligned", "orbslam3_a/planned", "mission_enu"])
def test_frame_names_merely_ending_in_ned_or_frd_are_allowed(frame):
    _transform("orbslam3_a/map", frame)


@pytest.mark.parametrize("frame", ["px4_local_ned", "uav_1/body_frd", "uav_1/ned_origin"])
def test_px4_ned_and_frd_frames_are_rejected(frame):
    with pytest.raises(ValidationError, match="converted at the adapter boundary"):
        _transform("orbslam3_a/map", frame)


@pytest.mark.parametrize("frame", ["uav_1/nonoptical", "uav_1/optical_link", "uav_1/camera"])
def test_camera_frame_must_end_in_an_optical_token(frame):
    observation = json.loads((FIXTURES / "valid" / "observation__with_pose.json").read_text())
    observation["camera_frame"] = frame
    with pytest.raises(ValidationError, match="must be an optical frame"):
        Observation.model_validate(observation)
