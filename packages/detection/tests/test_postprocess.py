"""Model output to source-image regions: coordinates, thresholds and contract conformance."""

import uuid

import numpy as np
import pytest
from argus_contracts.metadata import EventMetadata
from argus_contracts.observations import DepthEvidence, Observation
from argus_detection.postprocess import RawPrediction, regions_from_raw, to_pixel_box

SHA = "sha256:" + "ab" * 32


def raw(rows) -> RawPrediction:
    rows = np.array(rows, dtype=np.float64).reshape(-1, 5)
    return RawPrediction(person_scores=rows[:, 0], boxes_cxcywh=rows[:, 1:])


def test_normalized_boxes_map_onto_the_unpadded_640x480_source():
    """The 640x480 image is stretched to 640x640, so x scales by 640 and y by 480."""

    box = to_pixel_box((0.5, 0.5, 0.25, 0.1), 640, 480)
    assert (box.x_px, box.y_px, box.width_px, box.height_px) == (240.0, 216.0, 160.0, 48.0)


def test_boxes_are_clipped_and_empty_ones_dropped():
    box = to_pixel_box((0.0, 1.0, 0.2, 0.2), 640, 480)  # centred on the bottom-left corner
    assert (box.x_px, box.y_px, box.width_px, box.height_px) == (0.0, 432.0, 64.0, 48.0)
    assert to_pixel_box((1.2, 0.5, 0.1, 0.1), 640, 480) is None
    assert to_pixel_box((0.5, 0.5, 0.0, 0.1), 640, 480) is None


def test_every_box_lies_inside_the_image_exactly(config):
    rng = np.random.default_rng(87)
    rows = np.column_stack([rng.uniform(0.3, 1, 300), rng.uniform(-0.2, 1.2, (300, 4))])
    rows[:, 3:] = np.abs(rows[:, 3:])
    regions, _ = regions_from_raw(raw(rows), 640, 480, config, SHA)
    assert regions
    for region in regions:
        box = region.detection.box
        assert box.x_px + box.width_px <= 640 and box.y_px + box.height_px <= 480


def test_floor_threshold_order_and_limit(config):
    rows = [
        (0.04, 0.5, 0.5, 0.1, 0.1),  # below the record floor: dropped
        (0.30, 0.2, 0.2, 0.1, 0.1),  # candidate
        (0.10, 0.4, 0.4, 0.1, 0.1),  # retained, below the candidate threshold
        (0.95, 0.6, 0.6, 0.1, 0.1),  # candidate
        (0.50, 1.5, 1.5, 0.1, 0.1),  # outside the image: degenerate
    ]
    regions, degenerate = regions_from_raw(raw(rows), 640, 480, config, SHA)
    assert [r.query_index for r in regions] == [3, 1, 2]
    assert [r.rank for r in regions] == [0, 1, 2]
    assert [r.candidate for r in regions] == [True, True, False]
    assert degenerate == 1
    limited = config.model_copy(
        update={"thresholds": config.thresholds.model_copy(update={"max_records_per_image": 2})}
    )
    assert len(regions_from_raw(raw(rows), 640, 480, limited, SHA)[0]) == 2


def test_region_ids_are_stable_for_the_same_image_and_config(config):
    rows = [(0.9, 0.5, 0.5, 0.1, 0.1)]
    first = regions_from_raw(raw(rows), 640, 480, config, SHA)[0][0].candidate_id
    again = regions_from_raw(raw(rows), 640, 480, config, SHA)[0][0].candidate_id
    other = regions_from_raw(raw(rows), 640, 480, config, "sha256:" + "cd" * 32)[0][0]
    assert first == again != other.candidate_id


def test_malformed_model_output_is_refused(config):
    with pytest.raises(ValueError, match="expected"):
        regions_from_raw(RawPrediction(np.zeros(3), np.zeros((3, 3))), 640, 480, config, SHA)
    with pytest.raises(ValueError, match="non-finite"):
        regions_from_raw(raw([(np.nan, 0.5, 0.5, 0.1, 0.1)]), 640, 480, config, SHA)


def test_a_region_becomes_a_valid_observation_unchanged(config):
    """The immutable observation contract accepts the detector's Detection as it is."""

    rng = np.random.default_rng(1)
    rows = np.column_stack([rng.uniform(0.3, 1, 50), rng.uniform(0, 1, (50, 4))])
    regions, _ = regions_from_raw(raw(rows), 640, 480, config, SHA)
    artifact = {"path": "frames/1.png", "sha256": SHA, "media_type": "image/png"}
    for region in regions:
        Observation(
            metadata=EventMetadata(
                schema_version=1,
                run_id=uuid.uuid4(),
                producer_id="uav-1/perception",
                event_id=uuid.uuid4(),
                sequence=1,
                simulation_time_ns=1,
                recorded_at="2026-12-05T00:00:00Z",
            ),
            observation_id=uuid.uuid4(),
            uav_id="uav-1",
            capture_time_ns=1,
            left_image=artifact,
            right_image=artifact,
            image_width_px=640,
            image_height_px=480,
            calibration_sha256=SHA,
            camera_frame="uav_1/left_camera_optical",
            detection=region.detection,
            depth=DepthEvidence(method_version="none", valid_pixel_fraction=0),
            capture_pose=None,
        )
