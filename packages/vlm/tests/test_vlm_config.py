"""The committed VLM configs and pins (controlled checks: no weights or torch)."""

import json
from pathlib import Path

import pytest
from argus_vlm.config import (
    MINICPM_V_FILES,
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
NOT_MODEL_CONFIGS = (
    "screening-criteria-v1.json",
    "annotation-dev-v1.json",
    "annotation-live-standin-v1.json",
    "annotation-dev-v2.json",
    "annotation-live-standin-v2.json",
)
"""The screening criteria (#93) and the annotation settings (#94, #162: they pin a model
config)."""
CANDIDATES = [p for p in CONFIGS if p.name not in NOT_MODEL_CONFIGS]


def test_every_candidate_config_loads_with_its_pinned_prompt():
    assert len(CANDIDATES) == 16
    for path in CANDIDATES:
        config = load_config(path)
        assert path.stem == config.config_id
        prompt = load_prompt(config, path)
        assert prompt.count("<image:crop>") == 1


def test_every_checkpoint_of_a_variant_shares_every_task_setting():
    """#93: same pairs, same criteria. Only the checkpoint may differ within a variant."""

    for variant in ("json", "lines", "fields"):
        a, b, c = (
            load_config(CONFIG_DIR / f"{m}-{variant}-v1.json")
            for m in ("smolvlm-256m", "smolvlm2-500m", "minicpm-v4.6")
        )
        assert a.task_sha256 == b.task_sha256 == c.task_sha256
        assert a.model.repo_id == "HuggingFaceTB/SmolVLM-256M-Instruct"
        assert b.model.repo_id == "HuggingFaceTB/SmolVLM2-500M-Video-Instruct"
        assert c.model.repo_id == "openbmb/MiniCPM-V-4.6"
        assert a.images.sha256 == b.images.sha256 == c.images.sha256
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


MINICPM = CONFIG_DIR / "minicpm-v4.6-fields-v1.json"


def fake_minicpm_weights(tmp_path, preprocessor=None):
    config = load_config(MINICPM)
    folder = tmp_path / "minicpm"
    folder.mkdir(parents=True)
    family = {
        "config.json": {
            "architectures": ["MiniCPMV4_6ForConditionalGeneration"],
            "model_type": "minicpmv4_6",
        },
        "preprocessor_config.json": preprocessor
        or {
            "image_processor_type": "MiniCPMV4_6ImageProcessor",
            "processor_class": "MiniCPMV4_6Processor",
            "scale_resolution": 448,
            "patch_size": 14,
        },
    }
    for name in MINICPM_V_FILES:
        (folder / name).write_text(json.dumps(family[name]) if name in family else name)
    files = {name: file_sha256(folder / name) for name in MINICPM_V_FILES}
    pinned = config.model_copy(update={"model": config.model.model_copy(update={"files": files})})
    return folder, pinned


def test_minicpm_pins_its_own_files_and_tile(tmp_path):
    """MiniCPM-V 4.6 reads seven files and turns each image into one 448 px tile of 64 tokens."""

    config = load_config(MINICPM)
    assert set(config.model.files) == set(MINICPM_V_FILES)
    data = config.model_dump(mode="json")
    data["model"]["files"]["processor_config.json"] = data["model"]["files"]["config.json"]
    with pytest.raises(ValidationError, match="pin exactly"):
        VlmConfig.model_validate(data)
    folder, pinned = fake_minicpm_weights(tmp_path)
    assert set(verify_weights(pinned, folder)) == set(MINICPM_V_FILES)
    folder, pinned = fake_minicpm_weights(
        tmp_path / "x",
        {
            "image_processor_type": "MiniCPMV4_6ImageProcessor",
            "processor_class": "MiniCPMV4_6Processor",
            "scale_resolution": 980,
            "patch_size": 14,
        },
    )
    with pytest.raises(PinMismatch, match="scale_resolution"):
        verify_weights(pinned, folder)


def test_the_loaded_minicpm_processor_must_be_one_448_px_tile():
    from types import SimpleNamespace

    from argus_vlm.model import check_loaded_processor, image_processor_options

    config = load_config(MINICPM)
    assert image_processor_options(config) == {
        "backend": "pil",
        "slice_mode": False,
        "downsample_mode": "16x",
    }

    class MiniCPMV4_6ImageProcessorPil(SimpleNamespace):
        pass

    class MiniCPMV4_6Processor(SimpleNamespace):
        pass

    def loaded(**changes):
        values = dict(slice_mode=False, scale_resolution=448, patch_size=14, downsample_mode="16x")
        image = MiniCPMV4_6ImageProcessorPil(**(values | changes))
        return MiniCPMV4_6Processor(image_processor=image, slice_mode=image.slice_mode)

    check_loaded_processor(config, loaded())
    for change in ({"slice_mode": True}, {"downsample_mode": "4x"}, {"scale_resolution": 980}):
        with pytest.raises(PinMismatch, match="differs from the config"):
            check_loaded_processor(config, loaded(**change))


def test_the_v2_two_step_form_is_one_task_for_all_three_checkpoints():
    """Owner decision 2026-12-06: a new reply form, re-screened on all three checkpoints."""

    from argus_vlm.config import split_two_step

    configs = [
        load_config(CONFIG_DIR / f"{m}-twostep-v2.json")
        for m in ("smolvlm-256m", "smolvlm2-500m", "minicpm-v4.6")
    ]
    assert len({c.task_sha256 for c in configs}) == 1
    v2 = configs[0]
    assert (v2.output.strategy, v2.output.parse) == ("two_step", "person-line-then-json")
    assert v2.output.stop_strings == () and v2.output.reply_prefix == ""
    v1 = load_config(CONFIG_DIR / "smolvlm-256m-json-v1.json")
    assert v2.images == v1.images and v2.model == v1.model and v2.runtime == v1.runtime
    first, second = split_two_step(load_prompt(v2, CONFIG_DIR / "x.json"))
    assert "Start your reply with yes, no or unclear" in first
    assert '"person"' not in second and second.startswith("Now answer as one JSON object")
    for bad in (first, first + "\n### then\n<image:crop>", first + "\n### then\n "):
        with pytest.raises(PinMismatch):
            split_two_step(bad)
    data = v2.model_dump(mode="json")
    data["output"]["parse"] = "json-object-optional-fence"
    with pytest.raises(ValidationError, match="two_step"):
        VlmConfig.model_validate(data)
    data = v2.model_dump(mode="json")
    data["output"]["reply_prefix"] = "{"
    with pytest.raises(ValidationError, match="no reply prefix"):
        VlmConfig.model_validate(data)


def test_the_v3_forced_form_is_one_task_for_the_round_3_checkpoints():
    """Owner decision 2026-12-10: Qwen3.5-2B and Gemma 4 E2B with forced-valid answers; the
    same form once on MiniCPM-V 4.6 as a diagnostic."""

    from argus_vlm.config import GEMMA4_FILES, QWEN3_5_FILES, split_forced
    from argus_vlm.description import CONDITIONS, LANDMARKS, UNCERTAINTIES

    qwen, gemma, minicpm = (
        load_config(CONFIG_DIR / f"{m}-forced-v3.json")
        for m in ("qwen3.5-2b", "gemma-4-e2b", "minicpm-v4.6")
    )
    assert qwen.task_sha256 == gemma.task_sha256 == minicpm.task_sha256
    # #94's live stand-in (owner decision 2026-12-10): SmolVLM-256M in the same v3 task.
    standin = load_config(CONFIG_DIR / "smolvlm-256m-forced-v3.json")
    assert standin.task_sha256 == gemma.task_sha256
    assert standin.model.repo_id == "HuggingFaceTB/SmolVLM-256M-Instruct"
    assert standin.model.quantization is None
    assert set(qwen.model.files) == set(QWEN3_5_FILES)
    assert set(gemma.model.files) == set(GEMMA4_FILES)
    assert qwen.model.license == gemma.model.license == "apache-2.0"
    assert (qwen.output.strategy, qwen.output.parse) == ("forced", "json-object-optional-fence")
    assert qwen.processor.image_seq_len == 64 and qwen.images == minicpm.images
    intro, questions = split_forced(load_prompt(qwen, CONFIG_DIR / "x.json"))
    assert "<image:context>" in intro
    assert tuple(questions["landmarks"]) == LANDMARKS
    assert tuple(questions["conditions"]) == CONDITIONS
    assert tuple(questions["uncertain"]) == UNCERTAINTIES
    assert "yes, no or unclear" in questions["person"]
    text = load_prompt(qwen, CONFIG_DIR / "x.json")
    for bad in (
        text.replace("### support", "### supports"),
        text.replace("boat: Is there", "ship: Is there"),
        text.replace("blur: Is Image 1 blurry? Answer yes or no.\n", ""),
    ):
        with pytest.raises(PinMismatch):
            split_forced(bad)
    data = qwen.model_dump(mode="json")
    data["output"]["parse"] = "key-value-lines"
    with pytest.raises(ValidationError, match="forced"):
        VlmConfig.model_validate(data)


def test_quantization_is_pinned_with_the_checkpoint_and_absent_when_unused():
    qwen = load_config(CONFIG_DIR / "qwen3.5-2b-forced-v3.json")
    assert qwen.model.quantization == "bnb-int8"
    unquantized = load_config(CONFIG_DIR / "minicpm-v4.6-json-v1.json")
    assert "quantization" not in unquantized.model_dump(mode="json")["model"]
    # the committed v1 config hash is unchanged by the new optional field
    assert unquantized.sha256 == (
        "sha256:f62aefd7abd31d511064cc21b497bfd4bea4ddf5d7a16c17b2b3e14c8513fe0a"
    )
    nf4 = qwen.model.model_copy(update={"quantization": "bnb-nf4"})
    assert nf4 != qwen.model
    data = qwen.model_dump(mode="json")
    data["model"]["quantization"] = "gguf"
    with pytest.raises(ValidationError):
        VlmConfig.model_validate(data)


def test_round_3_processors_must_be_set_to_64_tokens_per_image():
    from types import SimpleNamespace

    from argus_vlm.model import check_loaded_processor, image_processor_options

    qwen = load_config(CONFIG_DIR / "qwen3.5-2b-forced-v3.json")
    gemma = load_config(CONFIG_DIR / "gemma-4-e2b-forced-v3.json")
    assert image_processor_options(qwen) == {
        "backend": "pil",
        "size": {"shortest_edge": 65536, "longest_edge": 65536},
    }
    assert image_processor_options(gemma) == {"backend": "pil", "max_soft_tokens": 70}

    def named(name, **values):
        return type(name, (SimpleNamespace,), {})(**values)

    def qwen_processor(pixels=65536):
        image = named(
            "Qwen2VLImageProcessorPil",
            size={"shortest_edge": pixels, "longest_edge": pixels},
            patch_size=16,
            merge_size=2,
        )
        return named("Qwen3VLProcessor", image_processor=image)

    def gemma_processor(budget=70):
        image = named(
            "Gemma4ImageProcessorPil", max_soft_tokens=budget, patch_size=16, pooling_kernel_size=3
        )
        return named("Gemma4Processor", image_processor=image)

    check_loaded_processor(qwen, qwen_processor())
    check_loaded_processor(gemma, gemma_processor())
    with pytest.raises(PinMismatch, match="max_pixels"):
        check_loaded_processor(qwen, qwen_processor(pixels=16777216))
    with pytest.raises(PinMismatch, match="max_soft_tokens"):
        check_loaded_processor(gemma, gemma_processor(budget=280))
