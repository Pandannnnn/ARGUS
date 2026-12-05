"""The versioned detector configuration and the weights pin (#87)."""

import json

import pytest
from argus_contracts.observations import Detection
from argus_detection.config import (
    DetectorConfig,
    WeightsMismatch,
    check_processor_config,
    verify_weights,
)
from argus_detection.model import check_loaded_processor
from pydantic import ValidationError


def test_the_committed_config_pins_the_approved_checkpoint(config):
    assert config.model.repo_id == "PekingU/rtdetr_r18vd"
    assert config.model.revision == "ac77a11ff0170a41b771c03264987f8ce2b0d753"
    assert config.model.license == "apache-2.0"
    assert config.model.files["model.safetensors"] == (
        "sha256:fe87a5a30f5daf298d10794c7682a63b6107986f97d6a770ba948d89e4340093"
    )
    assert config.selection.period_ns == 500_000_000  # the grill's starting 2 Hz
    assert config.runtime.device == "cuda"  # the acceptance demonstration is on the GPU
    assert config.input.width_px == 640 and config.input.height_px == 480  # stereo-v1


def test_hashes_identify_what_changed(config):
    raised = config.model_copy(
        update={"thresholds": config.thresholds.model_copy(update={"candidate": 0.5})}
    )
    assert raised.sha256 != config.sha256
    assert raised.preprocessing_sha256 == config.preprocessing_sha256
    resized = config.model_copy(update={"input": config.input.model_copy(update={"width_px": 320})})
    assert resized.preprocessing_sha256 != config.preprocessing_sha256


def test_detector_identity_fits_the_observation_contract(config):
    Detection.model_validate(
        {
            "box": {"x_px": 0, "y_px": 0, "width_px": 1, "height_px": 1},
            "confidence": 0.5,
            "detector": config.detector_name,
            "detector_version": config.detector_version,
            "preprocessing_sha256": config.preprocessing_sha256,
        }
    )


def test_thresholds_must_be_ordered(config):
    data = config.model_dump(mode="json")
    data["thresholds"]["record_floor"] = 0.6
    with pytest.raises(ValidationError, match="record_floor"):
        DetectorConfig.model_validate(data)


def test_unknown_fields_and_unpinned_files_are_refused(config):
    data = config.model_dump(mode="json")
    data["thresholds"]["nms_iou"] = 0.5
    with pytest.raises(ValidationError):
        DetectorConfig.model_validate(data)
    data = config.model_dump(mode="json")
    del data["model"]["files"]["model.safetensors"]
    with pytest.raises(ValidationError, match="pin exactly"):
        DetectorConfig.model_validate(data)


def test_only_the_pinned_files_are_accepted(fake_weights):
    folder, pinned = fake_weights
    assert set(verify_weights(pinned, folder)) == set(pinned.model.files)
    (folder / "model.safetensors").write_text("something else")
    with pytest.raises(WeightsMismatch, match="model.safetensors"):
        verify_weights(pinned, folder)
    (folder / "model.safetensors").unlink()
    with pytest.raises(WeightsMismatch, match="missing"):
        verify_weights(pinned, folder)


@pytest.mark.parametrize(
    "change",
    [{"do_pad": True}, {"do_normalize": True}, {"size": {"height": 640, "width": 480}}],
)
def test_a_processor_that_would_change_the_box_mapping_is_refused(config, processor_config, change):
    check_processor_config(config, processor_config)
    with pytest.raises(WeightsMismatch):
        check_processor_config(config, {**processor_config, **change})


class _Size:
    height, width = 640, 640


class _Processor:
    do_resize = True
    size = _Size()
    resample = 2
    do_rescale = True
    rescale_factor = 1 / 255
    do_normalize = False
    do_pad = False


def test_the_loaded_processor_is_checked_too(config):
    check_loaded_processor(config, _Processor())
    padded = _Processor()
    padded.do_pad = True
    with pytest.raises(WeightsMismatch, match="do_pad"):
        check_loaded_processor(config, padded)


def test_the_config_file_is_plain_json_with_a_status(config):
    assert "not frozen" in config.status
    assert json.loads(config.model_dump_json())["config_id"] == "rtdetr-r18vd-pilot-v1"
