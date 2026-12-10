"""The fixed sampling rule on exact synthetic disparity maps: resolved and unresolved cases."""

import math

import numpy as np
import pytest
from argus_contracts.observations import PixelBox
from argus_depth.geometry import back_project
from argus_depth.records import DepthUnresolved
from argus_depth.sampling import core_rect, region_rect, select_sample

H, W = 480, 640


def scene(background: float = 4.0) -> np.ndarray:
    """A whole-image background surface at one disparity (20 m for 4 px)."""

    return np.full((H, W), background, np.float32)


def box(x, y, w, h) -> PixelBox:
    return PixelBox(x_px=x, y_px=y, width_px=w, height_px=h)


def test_region_takes_the_pixels_whose_centres_lie_in_the_box(config):
    rect = region_rect(box(100.0, 50.0, 10.0, 20.0), W, H)
    assert (rect.u0, rect.v0, rect.u1, rect.v1) == (100, 50, 109, 69)
    rect = region_rect(box(100.4, 50.6, 9.2, 19.8), W, H)
    assert (rect.u0, rect.u1, rect.v0, rect.v1) == (100, 109, 51, 69)  # 50.5 < 50.6
    # Narrower than a pixel: the pixel holding the box centre.
    rect = region_rect(box(10.2, 10.2, 0.3, 0.3), W, H)
    assert (rect.u0, rect.u1, rect.v0, rect.v1) == (10, 10, 10, 10)
    core = core_rect(region_rect(box(100, 50, 10, 20), W, H), config.sampling)
    assert (core.u0, core.u1, core.v0, core.v1) == (102, 106, 55, 64)


def test_a_person_in_front_of_background_resolves_to_an_exact_point(calibration, config):
    disparity = scene(4.0)
    disparity[200:240, 300:316] = 8.0  # a person surface at 10 m
    sample = select_sample(disparity, box(296, 196, 24, 48), calibration, config.sampling)
    assert sample.status == "resolved" and sample.reason is None
    c = sample.candidate
    assert c.disparity_px == 8.0 and disparity[c.v_px, c.u_px] == 8.0
    assert sample.depth_m == pytest.approx(10.0)
    expected = back_project(c.u_px, c.v_px, 8.0, calibration)
    p = sample.point_camera
    assert (p.x_m, p.y_m, p.z_m) == pytest.approx(expected)
    assert sample.mode_fraction == 1.0 and sample.nearer_fraction == 0.0
    assert sample.surface_attribution == "unverified"
    # The background ring is a different surface.
    assert sample.surroundings_same_surface_fraction == 0.0


def test_the_selected_disparity_is_the_pixel_s_own_never_a_median(calibration, config):
    """On a sloping surface the chosen pixel keeps its own disparity, even if no pixel holds
    the region's median exactly."""

    disparity = scene(4.0)
    rows = np.linspace(7.9, 8.1, 40, dtype=np.float32)[:, None]
    disparity[200:240, 300:316] = rows + np.linspace(0, 0.03, 16, dtype=np.float32)[None, :]
    sample = select_sample(disparity, box(300, 200, 16, 40), calibration, config.sampling)
    c = sample.candidate
    assert sample.status == "resolved"
    assert c.disparity_px == pytest.approx(float(disparity[c.v_px, c.u_px]))
    assert sample.depth_m == pytest.approx(calibration.fx_baseline / c.disparity_px)


def test_no_valid_disparity_is_unresolved(calibration, config):
    disparity = scene()
    disparity[100:140, 100:120] = np.nan
    sample = select_sample(disparity, box(100, 100, 20, 40), calibration, config.sampling)
    assert sample.status == "unresolved"
    assert sample.reason is DepthUnresolved.NO_VALID_DISPARITY
    assert sample.point_camera is None and sample.depth_m is None
    assert sample.evidence(config.method_version).disparity_px is None


def test_mostly_invalid_disparity_is_unresolved(calibration, config):
    disparity = scene()
    disparity[100:140, 100:120] = np.nan
    disparity[118:122, 108:112] = 8.0  # a few valid pixels in the core
    sample = select_sample(disparity, box(100, 100, 20, 40), calibration, config.sampling)
    assert sample.reason is DepthUnresolved.INSUFFICIENT_VALID_DISPARITY
    assert 0 < sample.valid_fraction < config.sampling.min_valid_fraction
    evidence = sample.evidence(config.method_version)
    assert evidence.depth_m is None and evidence.valid_pixel_fraction == sample.valid_fraction


def test_two_competing_surfaces_in_the_core_are_ambiguous(calibration, config):
    """The core is half person (10 m) and half background (20 m): no single surface."""

    disparity = scene(4.0)
    disparity[100:140, 100:110] = 8.0
    sample = select_sample(disparity, box(100, 100, 20, 40), calibration, config.sampling)
    assert sample.reason is DepthUnresolved.AMBIGUOUS_SURFACES
    assert sample.candidate is not None and sample.point_camera is None


def test_background_selected_behind_a_person_is_rejected(calibration, config):
    """Background contamination: the core sees the far roof between the legs of a box whose
    edges hold a nearer surface. The rule may not report the background point."""

    disparity = scene(4.0)
    disparity[100:140, 100:120] = 8.0  # the person, nearer
    disparity[110:130, 105:115] = 4.0  # the core sees through to the background
    sample = select_sample(disparity, box(100, 100, 20, 40), calibration, config.sampling)
    assert sample.candidate.disparity_px == 4.0
    assert sample.reason is DepthUnresolved.NEARER_SURFACE_IN_REGION
    assert sample.nearer_fraction > config.sampling.max_nearer_fraction


def test_a_partly_occluded_person_is_rejected(calibration, config):
    """An awning nearer than the person covers the top of the region."""

    disparity = scene(4.0)
    disparity[100:140, 100:120] = 8.0  # the person
    disparity[100:116, 100:120] = 12.0  # the occluder in front of them
    sample = select_sample(disparity, box(100, 100, 20, 40), calibration, config.sampling)
    assert sample.candidate.disparity_px == 8.0
    assert sample.reason is DepthUnresolved.NEARER_SURFACE_IN_REGION


def test_a_head_slightly_nearer_than_the_torso_is_one_surface(calibration, config):
    """A standing person's parts differ in depth by well under the surface window."""

    disparity = scene(4.0)
    disparity[100:140, 100:120] = 8.0
    disparity[100:110, 105:115] = 8.0 * 10.0 / 9.8  # head 0.2 m nearer at 10 m
    sample = select_sample(disparity, box(100, 100, 20, 40), calibration, config.sampling)
    assert sample.status == "resolved" and sample.depth_m == pytest.approx(10.0)


def test_a_far_region_is_out_of_range(calibration, config):
    disparity = scene(0.5)
    sample = select_sample(disparity, box(300, 100, 10, 20), calibration, config.sampling)
    assert sample.reason is DepthUnresolved.OUT_OF_RANGE
    assert sample.candidate.disparity_px == 0.5


def test_regions_outside_or_too_small_are_unresolved(calibration, config):
    disparity = scene()
    outside = select_sample(disparity, box(700, 100, 10, 20), calibration, config.sampling)
    assert outside.reason is DepthUnresolved.REGION_TOO_SMALL and outside.region is None
    tiny = select_sample(disparity, box(100, 100, 2, 2), calibration, config.sampling)
    assert tiny.reason is DepthUnresolved.REGION_TOO_SMALL


def test_the_left_border_band_without_matches_is_no_valid_disparity(calibration, config):
    """The matcher cannot search left of its range: those pixels are invalid, not zero."""

    disparity = scene(4.0)
    disparity[:, : config.sgbm.num_disparities] = np.nan
    sample = select_sample(disparity, box(5, 100, 20, 40), calibration, config.sampling)
    assert sample.reason is DepthUnresolved.NO_VALID_DISPARITY


def test_the_tolerance_is_a_depth_window_with_a_noise_floor(calibration, config):
    from argus_depth.sampling import tolerance_px

    rule = config.sampling
    near = tolerance_px(16.0, rule, calibration)  # 5 m: the depth window dominates
    assert near == pytest.approx(16.0**2 * rule.surface_depth_m / calibration.fx_baseline)
    assert tolerance_px(2.0, rule, calibration) == rule.noise_floor_px  # 40 m: the noise floor
    assert all(math.isfinite(tolerance_px(d, rule, calibration)) for d in (0.5, 4, 40))


def test_rooftops_are_not_flattened(calibration, config):
    """Two people in the same image row at different depths (a roof and the water's edge)
    keep their own depths: nothing projects them onto one plane."""

    disparity = scene(4.0)
    disparity[200:240, 200:216] = 8.0  # on a roof, 10 m away
    disparity[200:240, 400:416] = 5.0  # lower and further, 16 m away
    roof = select_sample(disparity, box(200, 200, 16, 40), calibration, config.sampling)
    low = select_sample(disparity, box(400, 200, 16, 40), calibration, config.sampling)
    assert roof.depth_m == pytest.approx(10.0) and low.depth_m == pytest.approx(16.0)
    assert roof.point_camera.y_m != pytest.approx(low.point_camera.y_m)


@pytest.mark.parametrize(
    ("d", "reason"),
    [(47.0, DepthUnresolved.TOO_NEAR), (47.5, DepthUnresolved.TOO_NEAR), (46.5, None)],
)
def test_v2_refuses_a_sample_at_the_search_ceiling(calibration, config_v2, d, reason):
    """A surface nearer than the search reaches is reported at the ceiling (1.70 m for 47 px)
    by the matcher; v2 calls it too near instead of giving that depth."""

    disparity = scene(30.0)
    disparity[200:240, 300:316] = d
    sample = select_sample(disparity, box(300, 200, 16, 40), calibration, config_v2.sampling)
    assert sample.reason is reason
    assert sample.candidate.disparity_px == d
    if reason is not None:
        assert sample.depth_m is None and sample.point_camera is None


def test_v1_keeps_its_frozen_behaviour_at_the_search_ceiling(calibration, config):
    disparity = scene(30.0)
    disparity[200:240, 300:316] = 47.0
    sample = select_sample(disparity, box(300, 200, 16, 40), calibration, config.sampling)
    assert sample.status == "resolved"
    assert sample.depth_m == pytest.approx(calibration.fx_baseline / 47.0)
