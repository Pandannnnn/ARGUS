"""The committed VLM configs and pins (controlled checks: no weights or torch)."""

import json
from pathlib import Path

import pytest
from argus_vlm.config import (
    WEIGHT_FILES,
    PinMismatch,
    VlmConfig,
    file_sha256,
    load_config,
    load_prompt,
    split_prompt,
    verify_weights,
)
from pydantic import ValidationError

CONFIG_DIR = Path(__file__).resolve().parents[3] / "config" / "vlm"

CONFIGS = sorted(CONFIG_DIR.glob("*.json"))
CANDIDATES = [p for p in CONFIGS if p.name != "screening-criteria-v1.json"]


def test_every_candidate_config_loads_with_its_pinned_prompt():
    assert len(CANDIDATES) == 6
    for path in CANDIDATES:
        config = load_config(path)
        assert path.stem == config.config_id
        prompt = load_prompt(config, path)
        assert prompt.count("<image:crop>") == 1


def test_both_checkpoints_of_a_variant_share_every_task_setting():
    """#93: same pairs, same criteria. Only the checkpoint may differ within a variant."""

    for variant in ("json", "lines", "fields"):
        a, b = (
            load_config(CONFIG_DIR / f"{m}-{variant}-v1.json")
            for m in ("smolvlm-256m", "smolvlm2-500m")
        )
        assert a.task_sha256 == b.task_sha256
        assert a.model.repo_id == "HuggingFaceTB/SmolVLM-256M-Instruct"
        assert b.model.repo_id == "HuggingFaceTB/SmolVLM2-500M-Video-Instruct"
        assert a.images.sha256 == b.images.sha256
    json_cfg = load_config(CONFIG_DIR / "smolvlm-256m-json-v1.json")
    lines_cfg = load_config(CONFIG_DIR / "smolvlm-256m-lines-v1.json")
    assert json_cfg.task_sha256 != lines_cfg.task_sha256
    assert json_cfg.images == lines_cfg.images and json_cfg.model == lines_cfg.model


def test_the_bounds_are_one_tile_per_image_and_a_short_reply():
    for path in CANDIDATES:
        config = load_config(path)
        assert config.processor.do_image_splitting is False
        assert config.processor.longest_edge_px == config.images.crop.out_px == 512
        assert config.images.context.out_px == 512
        assert config.output.max_new_tokens <= 160
        if config.output.strategy == "per_field":
            assert config.output.max_new_tokens <= 40 and config.output.stop_strings == ("\n",)
        assert config.output.decoding == "greedy"
        assert config.queue.batch_size == 1 and config.queue.overflow == "drop_oldest"


def test_the_hash_covers_every_value(config):
    changed = config.model_copy(update={"status": "other"})
    assert changed.sha256 != config.sha256
    assert changed.task_sha256 == config.task_sha256


def test_a_processor_family_mismatch_is_refused(config):
    data = config.model_dump(mode="json")
    data["processor"]["processor"] = "SmolVLMProcessor"
    data["processor"]["image_processor"] = "SmolVLMImageProcessorPil"
    with pytest.raises(ValidationError, match="Idefics3Processor"):
        VlmConfig.model_validate(data)


def test_image_splitting_and_unknown_fields_are_refused(config):
    data = config.model_dump(mode="json")
    data["processor"]["do_image_splitting"] = True
    with pytest.raises(ValidationError):
        VlmConfig.model_validate(data)
    data = config.model_dump(mode="json")
    data["extra"] = 1
    with pytest.raises(ValidationError):
        VlmConfig.model_validate(data)


def test_every_checkpoint_file_must_be_pinned(config):
    data = config.model_dump(mode="json")
    del data["model"]["files"]["tokenizer.json"]
    with pytest.raises(ValidationError, match="pin exactly"):
        VlmConfig.model_validate(data)


def test_a_changed_prompt_is_refused(tmp_path, config):
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / config.prompt.file.split("/")[1]).write_text(
        "<image:crop> changed <image:context>"
    )
    with pytest.raises(PinMismatch, match="does not match the pinned"):
        load_prompt(config, tmp_path / "x.json")


def test_the_prompt_places_the_crop_before_the_context():
    assert split_prompt("a <image:crop> b <image:context> c") == ("a ", " b ", " c")
    bad_prompts = (
        "<image:crop>",
        "<image:context> <image:crop>",
        "<image:crop><image:crop><image:context>",
    )
    for bad in bad_prompts:
        with pytest.raises(PinMismatch):
            split_prompt(bad)


def fake_weights(tmp_path, config, overrides=None):
    folder = tmp_path / "weights"
    folder.mkdir()
    family = {
        "config.json": {
            "architectures": ["Idefics3ForConditionalGeneration"],
            "model_type": "idefics3",
        },
        "preprocessor_config.json": {
            "image_processor_type": "Idefics3ImageProcessor",
            "max_image_size": {"longest_edge": 512},
        },
        "processor_config.json": {"processor_class": "Idefics3Processor", "image_seq_len": 64},
    }
    for name, value in (overrides or {}).items():
        family[name] = value
    for name in WEIGHT_FILES:
        content = json.dumps(family[name]) if name in family else name
        (folder / name).write_text(content)
    files = {name: file_sha256(folder / name) for name in WEIGHT_FILES}
    pinned = config.model_copy(update={"model": config.model.model_copy(update={"files": files})})
    return folder, pinned


def test_pinned_weights_verify_and_others_are_refused(tmp_path, config):
    folder, pinned = fake_weights(tmp_path, config)
    assert set(verify_weights(pinned, folder)) == set(WEIGHT_FILES)
    with pytest.raises(PinMismatch, match="not the pinned files"):
        verify_weights(config, folder)
    (folder / "vocab.json").unlink()
    with pytest.raises(PinMismatch, match="vocab.json: missing"):
        verify_weights(pinned, folder)


def test_checkpoint_files_that_contradict_the_config_are_refused(tmp_path, config):
    folder, pinned = fake_weights(
        tmp_path,
        config,
        {"processor_config.json": {"processor_class": "Idefics3Processor", "image_seq_len": 81}},
    )
    with pytest.raises(PinMismatch, match="image_seq_len"):
        verify_weights(pinned, folder)


def test_per_field_prompts_ask_every_key_once_in_order():
    from argus_vlm.config import split_fields
    from argus_vlm.description import KEYS

    config = load_config(CONFIG_DIR / "smolvlm-256m-fields-v1.json")
    intro, questions = split_fields(load_prompt(config, CONFIG_DIR / "x.json"))
    assert tuple(questions) == KEYS
    assert "<image:context>" in intro and "### fields" not in intro
    for bad in (
        intro + "\n### fields\nperson: a?",
        intro + "\n### fields\n" + "\n".join(f"{k}: q" for k in reversed(KEYS)),
        "no fields section",
    ):
        with pytest.raises(PinMismatch):
            split_fields(bad)


def test_per_field_answers_join_as_unprefixed_key_value_lines(config):
    data = config.model_dump(mode="json")
    data["output"]["strategy"] = "per_field"
    with pytest.raises(ValidationError, match="key-value lines"):
        VlmConfig.model_validate(data)
