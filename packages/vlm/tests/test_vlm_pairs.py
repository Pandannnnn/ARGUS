"""Crop/context construction and the fixed pair-selection rules, on #87-format runs."""

import json
import uuid

import numpy as np
import pytest
from argus_contracts.observations import PixelBox
from argus_vlm.config import file_sha256
from argus_vlm.pairs import (
    SealedLayout,
    build_pilot_pairs,
    build_review_pairs,
    crop_window,
    make_images,
    open_pair,
    pair_id,
    read_pairs,
    write_pairs,
)
from PIL import Image


def box(x, y, w, h):
    return {"x_px": x, "y_px": y, "width_px": w, "height_px": h}


PERSON = (0.9, 0.5, 0.5, 0.05, 0.1)  # box 304,216 32x48
LOOSE = (0.8, 0.53, 0.5, 0.05, 0.1)  # the same person, shifted: IoU between 0.1 and 0.5
BACKGROUND = (0.5, 0.1, 0.1, 0.05, 0.05)  # 48,36 32x24, far from the person
PERSON_BOX = box(304, 216, 32, 48)


def test_the_crop_window_is_square_scaled_and_inside_the_frame(config):
    images = config.images
    small = crop_window(PixelBox(x_px=300, y_px=200, width_px=8, height_px=16), images)
    assert (small.width_px, small.height_px) == (64, 64)  # min_side_px
    assert (small.x_px, small.y_px) == (272, 176)  # centred
    big = crop_window(PixelBox(x_px=300, y_px=200, width_px=30, height_px=40), images)
    assert big.width_px == 120  # 3 x the longer side
    edge = crop_window(PixelBox(x_px=630, y_px=0, width_px=10, height_px=30), images)
    assert edge.x_px + edge.width_px == 640 and edge.y_px == 0
    huge = crop_window(PixelBox(x_px=0, y_px=0, width_px=600, height_px=470), images)
    assert huge.width_px == 480 and huge.height_px == 480


def test_images_arrive_at_tile_size_and_the_frame_is_untouched(config):
    rgb = np.full((480, 640, 3), 40, np.uint8)
    before = rgb.copy()
    window = PixelBox(x_px=100, y_px=100, width_px=64, height_px=64)
    crop, context = make_images(rgb, window, config.images)
    assert crop.size == context.size == (512, 512)
    assert (rgb == before).all()
    ctx = np.asarray(context)
    assert (ctx[:10] == 0).all()  # letterbox above the frame (aspect ratio kept)
    marker = np.array(config.images.context.marker_rgb)
    assert (np.abs(ctx.astype(int) - marker).sum(axis=2) < 60).any()  # the outline is drawn
    assert (np.asarray(crop) == 40).all()  # the crop holds frame pixels only
    with pytest.raises(ValueError, match="640x480"):
        make_images(np.zeros((10, 10, 3), np.uint8), window, config.images)


def test_pair_ids_are_deterministic_uuid4():
    a = pair_id("sha256:" + "1" * 64, uuid.UUID(int=5), "sha256:" + "2" * 64)
    assert a == pair_id("sha256:" + "1" * 64, uuid.UUID(int=5), "sha256:" + "2" * 64)
    assert a.version == 4
    assert a != pair_id("sha256:" + "1" * 64, uuid.UUID(int=6), "sha256:" + "2" * 64)


def test_the_review_rule_takes_one_matched_and_one_background_candidate(
    tmp_path, config, make_detector_run, labels
):
    records = make_detector_run(tmp_path / "run", [0, 500_000_000], [PERSON, LOOSE, BACKGROUND])
    path = labels(tmp_path / "labels.jsonl", [(records[0], [PERSON_BOX]), (records[1], [])])
    pairs = build_review_pairs(path, [tmp_path / "run"], config.images, tmp_path / "pairs")
    first = [p for p in pairs if p.image_id == records[0].image_id]
    assert [p.hint.rule for p in first] == ["matched", "background"]
    assert first[0].hint.best_iou > 0.5 and first[0].hint.person_height_px == 48
    assert first[1].hint.best_iou == 0
    # A frame with no reference person: its top candidate is background, the loose one too.
    second = [p for p in pairs if p.image_id == records[1].image_id]
    assert [p.hint.rule for p in second] == ["background"]
    assert second[0].detection.confidence == pytest.approx(0.9)
    for pair in pairs:
        assert pair.selection == "review"
        assert pair.source_image == records[0 if pair in first else 1].image
        crop, context = open_pair(tmp_path / "pairs", pair)
        assert crop.size == (512, 512)
        assert pair.images_sha256 == config.images.sha256


def test_review_frames_must_be_owner_checked_and_exactly_present(
    tmp_path, config, make_detector_run, labels
):
    records = make_detector_run(tmp_path / "run", [0], [PERSON])
    path = labels(tmp_path / "labels.jsonl", [(records[0], [PERSON_BOX])], checked_by=None)
    with pytest.raises(ValueError, match="not owner-checked"):
        build_review_pairs(path, [tmp_path / "run"], config.images, tmp_path / "pairs")
    other = make_detector_run(tmp_path / "other", [7_000_000_000], [PERSON])
    path = labels(tmp_path / "labels2.jsonl", [(other[0], [PERSON_BOX])])
    with pytest.raises(ValueError, match="no detector run holds"):
        build_review_pairs(path, [tmp_path / "run"], config.images, tmp_path / "pairs")


def test_a_changed_frame_or_image_is_refused(tmp_path, config, make_detector_run, labels):
    records = make_detector_run(tmp_path / "run", [0], [PERSON])
    path = labels(tmp_path / "labels.jsonl", [(records[0], [PERSON_BOX])])
    frame = tmp_path / "run" / records[0].image.path
    Image.fromarray(np.zeros((480, 640, 3), np.uint8)).save(frame)
    with pytest.raises(ValueError, match="does not match the record"):
        build_review_pairs(path, [tmp_path / "run"], config.images, tmp_path / "pairs")


def test_pilot_pairs_skip_reference_frames(tmp_path, config, make_detector_run, labels):
    times = [0, 500_000_000, 1_000_000_000]
    records = make_detector_run(tmp_path / "run", times, [PERSON])
    path = labels(tmp_path / "labels.jsonl", [(records[0], [PERSON_BOX])])
    [pair] = build_pilot_pairs([tmp_path / "run"], config.images, tmp_path / "p", path, 1)
    assert pair.image_id == records[2].image_id and pair.selection == "pilot"
    assert build_pilot_pairs([tmp_path / "run"], config.images, tmp_path / "q", path, 5) == []


def test_pair_sets_are_written_once_and_checked_when_read(
    tmp_path, config, make_detector_run, labels
):
    records = make_detector_run(tmp_path / "run", [0], [PERSON])
    path = labels(tmp_path / "labels.jsonl", [(records[0], [PERSON_BOX])])
    out = tmp_path / "pairs"
    pairs = build_review_pairs(path, [tmp_path / "run"], config.images, out)
    write_pairs(pairs, out)
    assert read_pairs(out) == pairs
    with pytest.raises(FileExistsError):
        write_pairs(pairs, out)
    crop = out / pairs[0].crop.path
    Image.new("RGB", (512, 512)).save(crop)
    assert file_sha256(crop) != pairs[0].crop.sha256
    with pytest.raises(ValueError, match="does not match the pair"):
        open_pair(out, pairs[0])


def test_the_sealed_layout_is_refused(tmp_path, config, make_detector_run, labels):
    records = make_detector_run(
        tmp_path / "run", [0], [PERSON], conditions={"layout": "flood-eval-a"}
    )
    path = labels(tmp_path / "labels.jsonl", [(records[0], [PERSON_BOX])])
    with pytest.raises(SealedLayout):
        build_review_pairs(path, [tmp_path / "run"], config.images, tmp_path / "pairs")
    with pytest.raises(SealedLayout):
        build_pilot_pairs([tmp_path / "flood_eval-run"], config.images, tmp_path / "p", None, 0)
    manifest = json.loads((tmp_path / "run" / "run.json").read_text())
    assert manifest["conditions"]["layout"] == "flood-eval-a"
