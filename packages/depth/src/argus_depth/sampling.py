"""The fixed sample selection/rejection rules ``supported-core-mode/v1`` (#88) and ``/v2`` (#147).

Given the left image's disparity map and one detector box, the rule either names one
*supported sample* — an actual pixel whose own disparity gives the depth — or an explicit
unresolved reason. It never pairs a pixel with a depth taken from elsewhere (a median of the
region, a ground or water plane, a SLAM map), and it never invents an uncertainty.

1. **Region.** The pixels whose centres lie inside the box. **Core:** the centred
   ``core_width_fraction × core_height_fraction`` part of it, where the person is most likely
   and the surroundings least. Fewer than ``min_core_samples`` core pixels: ``region_too_small``.
2. **Valid samples.** Core pixels with a finite positive disparity. None:
   ``no_valid_disparity``; fewer than ``min_valid_fraction`` of the core:
   ``insufficient_valid_disparity``.
3. **One surface.** Around disparity ``d`` a surface spans ``± tol(d)``, with
   ``tol(d) = max(noise_floor_px, d² · surface_depth_m / (fx · baseline))``: a fixed depth
   window that never shrinks below the matcher's noise. The **mode** is the valid core sample
   with the most valid core samples inside its window (ties: nearest the core centre, then
   nearer surface, then row and column). Its members are the samples within its window.
   Fewer than ``min_mode_fraction`` of the valid core samples: ``ambiguous_surfaces``.
4. **Supported sample.** The member whose disparity is closest to the members' median (ties:
   nearest the core centre, then row and column). Its own pixel and its own disparity are the
   result.
5. **Range.** A disparity below ``min_disparity_px``: ``out_of_range``. ``v2`` only: a
   disparity at or above ``ceiling_disparity_px``, the matcher's search ceiling: ``too_near``.
   The matcher cannot report more than its ceiling, so a nearer surface ends up there with a
   depth that is too far.
6. **Nothing nearer.** If more than ``max_nearer_fraction`` of the whole region's valid
   samples lie nearer than the supported sample by more than its window, the selected surface
   may be background behind the person, or the person may be partly hidden by something in
   front: ``nearer_surface_in_region``.

A resolved sample is consistent, not proven: depth cannot show the surface is the person's
(``surface_attribution`` stays ``unverified``). The ring around the box only feeds the
informational ``surroundings_same_surface_fraction``.
"""

import math

import numpy as np
from argus_contracts.observations import PixelBox

from argus_depth.calibration import StereoCalibration
from argus_depth.config import Sampling
from argus_depth.geometry import back_project
from argus_depth.records import DepthSample, DepthUnresolved, PixelRect, Point, Sample


def region_rect(box: PixelBox, width: int, height: int) -> PixelRect | None:
    """Pixels whose centres ``(u + 0.5, v + 0.5)`` lie in ``[x, x + w) × [y, y + h)``.

    A box narrower than a pixel keeps the one pixel holding its centre. None if the box lies
    outside the image.
    """

    def span(start: float, size: float, limit: int) -> tuple[int, int] | None:
        lo = math.ceil(start - 0.5)
        hi = math.ceil(start + size - 0.5) - 1
        if hi < lo:
            lo = hi = math.floor(start + size / 2)
        lo, hi = max(lo, 0), min(hi, limit - 1)
        return (lo, hi) if lo <= hi else None

    us = span(box.x_px, box.width_px, width)
    vs = span(box.y_px, box.height_px, height)
    if us is None or vs is None:
        return None
    return PixelRect(u0=us[0], v0=vs[0], u1=us[1], v1=vs[1])


def core_rect(region: PixelRect, rule: Sampling) -> PixelRect:
    def centred(lo: int, hi: int, fraction: float) -> tuple[int, int]:
        n = hi - lo + 1
        keep = max(1, round(n * fraction))
        start = lo + (n - keep) // 2
        return start, start + keep - 1

    u0, u1 = centred(region.u0, region.u1, rule.core_width_fraction)
    v0, v1 = centred(region.v0, region.v1, rule.core_height_fraction)
    return PixelRect(u0=u0, v0=v0, u1=u1, v1=v1)


def tolerance_px(disparity: float, rule: Sampling, calibration: StereoCalibration) -> float:
    return max(rule.noise_floor_px, disparity**2 * rule.surface_depth_m / calibration.fx_baseline)


def _samples(disparity: np.ndarray, rect: PixelRect):
    window = disparity[rect.v0 : rect.v1 + 1, rect.u0 : rect.u1 + 1]
    vs, us = np.nonzero(np.isfinite(window) & (window > 0))
    return us + rect.u0, vs + rect.v0, window[vs, us].astype(np.float64)


def _ring_fraction(
    disparity: np.ndarray, region: PixelRect, ring: int, d: float, tol: float
) -> float | None:
    h, w = disparity.shape
    outer = disparity[
        max(region.v0 - ring, 0) : min(region.v1 + ring, h - 1) + 1,
        max(region.u0 - ring, 0) : min(region.u1 + ring, w - 1) + 1,
    ].copy()
    inner_v0 = region.v0 - max(region.v0 - ring, 0)
    inner_u0 = region.u0 - max(region.u0 - ring, 0)
    outer[
        inner_v0 : inner_v0 + region.v1 - region.v0 + 1,
        inner_u0 : inner_u0 + region.u1 - region.u0 + 1,
    ] = np.nan
    values = outer[np.isfinite(outer) & (outer > 0)]
    if values.size == 0:
        return None
    return float(np.mean(np.abs(values - d) <= tol))


def select_sample(
    disparity: np.ndarray,
    box: PixelBox,
    calibration: StereoCalibration,
    rule: Sampling,
) -> DepthSample:
    """Apply the configured rule to one box on a float disparity map (NaN invalid)."""

    if disparity.shape != (calibration.height_px, calibration.width_px):
        raise ValueError(f"disparity is {disparity.shape}, the calibration is not")
    region = region_rect(box, calibration.width_px, calibration.height_px)
    if region is None:
        return DepthSample(status="unresolved", reason=DepthUnresolved.REGION_TOO_SMALL)
    core = core_rect(region, rule)
    base = {"region": region, "core": core, "core_pixels": core.pixels}
    if core.pixels < rule.min_core_samples:
        return DepthSample(status="unresolved", reason=DepthUnresolved.REGION_TOO_SMALL, **base)

    us, vs, ds = _samples(disparity, core)
    _, _, region_ds = _samples(disparity, region)
    base |= {"core_valid": int(ds.size), "region_valid": int(region_ds.size)}
    if ds.size == 0:
        return DepthSample(status="unresolved", reason=DepthUnresolved.NO_VALID_DISPARITY, **base)
    if ds.size / core.pixels < rule.min_valid_fraction:
        return DepthSample(
            status="unresolved", reason=DepthUnresolved.INSUFFICIENT_VALID_DISPARITY, **base
        )

    # 3. The mode: the sample with the most samples within its own surface window.
    centre_u, centre_v = (core.u0 + core.u1) / 2, (core.v0 + core.v1) / 2
    dist = np.hypot(us - centre_u, vs - centre_v)
    order = np.sort(ds)
    tols = np.array([tolerance_px(d, rule, calibration) for d in ds])
    support = np.searchsorted(order, ds + tols, side="right") - np.searchsorted(
        order, ds - tols, side="left"
    )
    best = np.lexsort((us, vs, -ds, dist, -support))[0]
    mode_d, mode_tol = ds[best], tols[best]
    members = np.abs(ds - mode_d) <= mode_tol
    mode_fraction = float(members.mean())
    m_us, m_vs, m_ds, m_dist = us[members], vs[members], ds[members], dist[members]
    base |= {
        "mode_fraction": mode_fraction,
        "mode_disparity_range_px": (float(m_ds.min()), float(m_ds.max())),
    }

    # 4. The supported sample: an actual member pixel with its own disparity.
    median = float(np.median(m_ds))
    pick = np.lexsort((m_us, m_vs, m_dist, np.abs(m_ds - median)))[0]
    u, v, d = int(m_us[pick]), int(m_vs[pick]), float(m_ds[pick])
    tol = tolerance_px(d, rule, calibration)
    nearer = float(np.mean(region_ds > d + tol)) if region_ds.size else 0.0
    base |= {
        "candidate": Sample(u_px=u, v_px=v, disparity_px=d),
        "tolerance_px": tol,
        "nearer_fraction": nearer,
        "surroundings_same_surface_fraction": _ring_fraction(
            disparity, region, rule.surroundings_ring_px, d, tol
        ),
    }
    if mode_fraction < rule.min_mode_fraction:
        return DepthSample(status="unresolved", reason=DepthUnresolved.AMBIGUOUS_SURFACES, **base)
    if d < rule.min_disparity_px:
        return DepthSample(status="unresolved", reason=DepthUnresolved.OUT_OF_RANGE, **base)
    if rule.ceiling_disparity_px is not None and d >= rule.ceiling_disparity_px:
        return DepthSample(status="unresolved", reason=DepthUnresolved.TOO_NEAR, **base)
    if nearer > rule.max_nearer_fraction:
        return DepthSample(
            status="unresolved", reason=DepthUnresolved.NEARER_SURFACE_IN_REGION, **base
        )
    x, y, z = back_project(u, v, d, calibration)
    return DepthSample(
        status="resolved",
        depth_m=z,
        point_camera=Point(x_m=x, y_m=y, z_m=z),
        **base,
    )
