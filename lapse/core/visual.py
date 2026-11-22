"""Visual jump score per frame (VIS-R3) and the hint threshold T (VIS-R5).

A pure core function over numpy RGB frames (VIS-R9). No Qt, no disk I/O.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from PIL import Image

RADIUS = 7
LONG_EDGE = 480
BAND_WIDTH = 32
BANDS = 8
MIN_SHARE = 0.02
DEFAULT_THRESHOLD = 0.04

_WEIGHTS = np.array([0.2126, 0.7152, 0.0722], np.float32)


@dataclass(frozen=True)
class BandScores:
    residuals: np.ndarray
    score: np.ndarray


def luma(frame: np.ndarray) -> np.ndarray:
    """Y on the 8-bit scale after shrinking the long edge to at most ``LONG_EDGE``."""
    rgb = np.asarray(frame)
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("frame must be an HxWx3 RGB array")
    im = Image.fromarray(np.clip(np.rint(rgb), 0, 255).astype(np.uint8), "RGB")
    im.thumbnail((LONG_EDGE, LONG_EDGE))
    return np.asarray(im, np.float32) @ _WEIGHTS


def band_scores(frames: Sequence[np.ndarray], radius: int = RADIUS) -> BandScores:
    """Band residuals against the windowed median reference, and their max per frame.

    Bands 1 to 7 are columns 0 to 6 of ``residuals``; skipped bands are NaN.
    The window keeps ``2 * radius + 1`` frames and shifts inward at the ends.
    """
    if not len(frames):
        raise ValueError("frames must not be empty")
    y = np.stack([luma(f) for f in frames])
    n = len(y)
    width = 2 * radius + 1
    residuals = np.full((n, BANDS - 1), np.nan)
    for i in range(n):
        lo = min(max(0, i - radius), max(0, n - width))
        ref = np.median(y[lo : lo + width], axis=0)
        band = np.minimum((ref // BAND_WIDTH).astype(int), BANDS - 1)
        for b in range(1, BANDS):
            m = band == b
            if m.mean() >= MIN_SHARE:
                residuals[i, b - 1] = abs(np.log2(y[i][m].mean() + 1) - np.log2(ref[m].mean() + 1))
    kept = ~np.isnan(residuals)
    score = np.where(kept, residuals, 0.0).max(axis=1)
    return BandScores(residuals=residuals, score=score)


def flagged(
    scores: Sequence[float] | np.ndarray, threshold: float = DEFAULT_THRESHOLD
) -> tuple[bool, list[int]]:
    """Whether any score exceeds ``threshold``, and the frames that do (strictly greater)."""
    over = np.flatnonzero(np.asarray(scores, dtype=float) > threshold)
    return bool(len(over)), [int(i) for i in over]
