"""Left-reference disparity with OpenCV's CPU ``StereoSGBM`` (the owner's starting method).

The matcher returns fixed-point disparities (1/16 px). That raw ``int16`` map is the kept
evidence; :func:`to_float` turns it into pixels with NaN wherever the matcher found no valid
match (below ``min_disparity``: occlusions, failed left-right or uniqueness checks, speckle
filtering, and the left border band the search range cannot reach).

A configuration with ``left_padding_px`` (#147) adds that many blank columns to the left of
both grayscale images before matching and crops them from the result, so the left band is
searched too. The map keeps the image's size either way.

Reference: https://docs.opencv.org/4.x/d2/d85/classcv_1_1StereoSGBM.html
"""

import io

import cv2
import numpy as np

from argus_depth.config import DepthConfig

DISP_SCALE = 16
_MODES = {
    "sgbm": cv2.STEREO_SGBM_MODE_SGBM,
    "hh": cv2.STEREO_SGBM_MODE_HH,
    "sgbm_3way": cv2.STEREO_SGBM_MODE_SGBM_3WAY,
    "hh4": cv2.STEREO_SGBM_MODE_HH4,
}


class StereoMatcher:
    def __init__(self, config: DepthConfig) -> None:
        self.config = config
        s = config.sgbm
        cv2.setNumThreads(config.runtime.threads)
        self._sgbm = cv2.StereoSGBM_create(
            minDisparity=s.min_disparity,
            numDisparities=s.num_disparities,
            blockSize=s.block_size,
            P1=s.p1,
            P2=s.p2,
            disp12MaxDiff=s.disp12_max_diff,
            uniquenessRatio=s.uniqueness_ratio,
            speckleWindowSize=s.speckle_window_size,
            speckleRange=s.speckle_range,
            preFilterCap=s.pre_filter_cap,
            mode=_MODES[s.mode],
        )

    def check_pair(self, left: np.ndarray, right: np.ndarray) -> None:
        spec = self.config.input
        shape = (spec.height_px, spec.width_px, 3)
        for name, image in (("left", left), ("right", right)):
            if image.shape != shape or image.dtype != np.uint8:
                raise ValueError(
                    f"expected a {spec.width_px}x{spec.height_px} rgb8 {name} image, got "
                    f"{image.shape} {image.dtype}"
                )

    def compute(self, left: np.ndarray, right: np.ndarray) -> np.ndarray:
        """The raw fixed-point (1/16 px) disparity of the left image, ``int16``."""

        self.check_pair(left, right)
        gray_l = cv2.cvtColor(left, cv2.COLOR_RGB2GRAY)
        gray_r = cv2.cvtColor(right, cv2.COLOR_RGB2GRAY)
        pad = self.config.sgbm.left_padding_px
        if not pad:
            return self._sgbm.compute(gray_l, gray_r)
        gray_l, gray_r = (
            cv2.copyMakeBorder(g, 0, 0, pad, 0, cv2.BORDER_CONSTANT, value=0)
            for g in (gray_l, gray_r)
        )
        return np.ascontiguousarray(self._sgbm.compute(gray_l, gray_r)[:, pad:])


def to_float(raw: np.ndarray, min_disparity: int = 0) -> np.ndarray:
    """Disparity in pixels, NaN where the matcher marked no valid match."""

    disparity = raw.astype(np.float32) / DISP_SCALE
    disparity[raw < min_disparity * DISP_SCALE] = np.nan
    return disparity


MEDIA_TYPE = "application/x-npz"
"""Stored disparity artifacts: a compressed NumPy archive holding ``disparity_x16``."""


def encode(raw: np.ndarray) -> bytes:
    """Lossless compressed bytes of the raw map: the stored disparity artifact."""

    buffer = io.BytesIO()
    np.savez_compressed(buffer, disparity_x16=raw.astype(np.int16))
    return buffer.getvalue()


def decode(data: bytes) -> np.ndarray:
    with np.load(io.BytesIO(data), allow_pickle=False) as archive:
        return archive["disparity_x16"]
