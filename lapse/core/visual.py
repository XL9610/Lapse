"""Visual jump score (VIS-R3), hint threshold T (VIS-R5) and the deflicker LUTs (VIS-R6 to R8).

Pure core functions over numpy RGB frames (VIS-R9). No Qt, no disk I/O.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
from PIL import Image

from lapse.core.meter import lum_ev

RADIUS = 7
LONG_EDGE = 480
BAND_WIDTH = 32
BANDS = 8
MIN_SHARE = 0.02
DEFAULT_THRESHOLD = 0.04
DEFAULT_STRENGTH = 100.0
STRENGTH_MIN = 0
STRENGTH_MAX = 100
RADIUS_MIN = 0
MIN_PIXELS = 20
FULL_PIXELS = 200
SMOOTH_WIDTH = 9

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


def _window_start(i: int, n: int, radius: int) -> int:
    """First frame of the ``2 * radius + 1`` window for frame i, shifted inward at the ends."""
    return min(max(0, i - radius), max(0, n - (2 * radius + 1)))


def window_bounds(i: int, n: int, radius: int) -> tuple[int, int]:
    """The frames ``lo:hi`` of frame i's window of n frames: ``2 * radius + 1`` of them, or all."""
    lo = _window_start(i, n, radius)
    return lo, min(n, lo + 2 * radius + 1)


def _stack(window: Sequence[np.ndarray], k: int) -> np.ndarray:
    """The pictures of ``window`` as one array at the size of ``window[k]``. Only a picture of
    another size is resized: a crop that changes between key frames gives such pictures."""
    height, width = window[k].shape[:2]
    return np.stack(
        [
            p
            if p.shape[:2] == (height, width)
            else np.asarray(Image.fromarray(p).resize((width, height), Image.Resampling.BILINEAR))
            for p in window
        ]
    )


def band_residuals(window: Sequence[np.ndarray], k: int) -> np.ndarray:
    """The 7 band residuals (bands 1 to 7; skipped bands NaN) of ``window[k]`` against the window.

    ``window`` is the ``luma`` of the frames ``window_bounds`` gives for the frame.
    """
    y = _stack(window, k)
    ref = np.median(y, axis=0)
    band = np.minimum((ref // BAND_WIDTH).astype(int), BANDS - 1)
    row = np.full(BANDS - 1, np.nan)
    for b in range(1, BANDS):
        m = band == b
        if m.mean() >= MIN_SHARE:
            row[b - 1] = abs(np.log2(y[k][m].mean() + 1) - np.log2(ref[m].mean() + 1))
    return row


def luma_scores(lumas: Sequence[np.ndarray], radius: int = RADIUS) -> BandScores:
    """`band_scores` over frames already reduced by ``luma``."""
    if not len(lumas):
        raise ValueError("frames must not be empty")
    n = len(lumas)
    residuals = np.empty((n, BANDS - 1))
    for i in range(n):
        lo, hi = window_bounds(i, n, radius)
        residuals[i] = band_residuals(lumas[lo:hi], i - lo)
    kept = ~np.isnan(residuals)
    score = np.where(kept, residuals, 0.0).max(axis=1)
    return BandScores(residuals=residuals, score=score)


def band_scores(frames: Sequence[np.ndarray], radius: int = RADIUS) -> BandScores:
    """Band residuals against the windowed median reference, and their max per frame.

    Bands 1 to 7 are columns 0 to 6 of ``residuals``; skipped bands are NaN.
    The window keeps ``2 * radius + 1`` frames and shifts inward at the ends.
    """
    if not len(frames):
        raise ValueError("frames must not be empty")
    return luma_scores([luma(f) for f in frames], radius)


def flagged(
    scores: Sequence[float] | np.ndarray, threshold: float = DEFAULT_THRESHOLD
) -> tuple[bool, list[int]]:
    """Whether any score exceeds ``threshold``, and the frames that do (strictly greater)."""
    over = np.flatnonzero(np.asarray(scores, dtype=float) > threshold)
    return bool(len(over)), [int(i) for i in over]


def _level_stats(values: np.ndarray, reference: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The ``level_offsets`` result and the pixel count of every level."""
    v = np.asarray(values).ravel().astype(np.intp)
    counts = np.bincount(v, minlength=256)
    sums = np.bincount(v, weights=np.asarray(reference, np.float64).ravel(), minlength=256)
    good = np.flatnonzero(counts >= MIN_PIXELS)
    if not len(good):
        return np.zeros(256), counts
    weight = np.minimum(counts[good] / FULL_PIXELS, 1.0)
    offset = (sums[good] / counts[good] - good) * weight
    return np.interp(np.arange(256), good, offset), counts


def level_offsets(values: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """VIS-R6 steps 2-3 for one channel: the weighted offset per level, before smoothing.

    Levels with ``MIN_PIXELS`` or more pixels take (fit - v) * min(n / ``FULL_PIXELS``, 1);
    the others are interpolated from those levels and held flat past the outermost ones.
    """
    return _level_stats(values, reference)[0]


def _smooth(offset: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """The mean of ``offset`` over ``SMOOTH_WIDTH`` levels weighted by ``weight``.

    Windows are cut at the ends of the table; a window of zero weight keeps its own offset.
    """
    pad = SMOOTH_WIDTH // 2
    box = np.ones(SMOOTH_WIDTH)
    total = np.convolve(np.pad(weight, pad), box, mode="valid")
    mass = np.convolve(np.pad(weight * offset, pad), box, mode="valid")
    return np.where(total > 0, mass / np.where(total > 0, total, 1.0), offset)


def _isotonic(y: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """Non-decreasing fit of ``y`` with positive ``weight`` (pool adjacent violators)."""
    means: list[float] = []
    weights: list[float] = []
    sizes: list[int] = []
    for value, w in zip(y.tolist(), weight.tolist(), strict=True):
        means.append(value)
        weights.append(w)
        sizes.append(1)
        while len(means) > 1 and means[-2] > means[-1]:
            w2 = weights[-2] + weights[-1]
            means[-2] = (means[-2] * weights[-2] + means[-1] * weights[-1]) / w2
            weights[-2] = w2
            sizes[-2] += sizes[-1]
            del means[-1], weights[-1], sizes[-1]
    return np.repeat(means, sizes)


def _fit_channel(values: np.ndarray, reference: np.ndarray, strength: float) -> np.ndarray:
    """The 256-entry LUT of one channel (VIS-R6 steps 2-5)."""
    identity = np.arange(256, dtype=np.float64)
    offset, counts = _level_stats(values, reference)
    weight = counts.astype(np.float64)
    weight[[0, 255]] = 0.0
    fitted = np.clip(identity + _smooth(offset, weight), 0, 255)
    used = np.flatnonzero(weight > 0)
    if len(used):
        correction = _isotonic(fitted[used], weight[used]) - used
        fitted = np.clip(identity + np.interp(identity, used, correction), 0, 255)
    else:
        fitted = identity.copy()
    fitted[0] = np.clip(fitted[1] - 1, 0, 255)
    fitted[255] = np.clip(fitted[254] + 1, 0, 255)
    return identity + strength / 100 * (fitted - identity)


def fit_lut(window: Sequence[np.ndarray], k: int, strength: float = DEFAULT_STRENGTH) -> np.ndarray:
    """The ``(3, 256)`` LUT of ``window[k]`` against the median of ``window`` (VIS-R6).

    ``window`` holds the frames ``window_bounds`` gives for the frame, as 8-bit RGB arrays.
    Step 4: levels 0 and 255 take no part; the others are smoothed with a 9-level mean
    weighted by pixel count, then made non-decreasing by a pixel-count-weighted isotonic
    regression (the correction of levels without pixels is interpolated and held flat past
    the outermost ones). Levels 0 and 255 copy the corrections of levels 1 and 254.
    """
    stack = _stack([np.asarray(f, np.uint8) for f in window], k)
    if stack.ndim != 4 or stack.shape[3] != 3:
        raise ValueError("frames must be HxWx3 RGB arrays")
    ref = np.median(stack, axis=0)
    return np.stack([_fit_channel(stack[k, ..., c], ref[..., c], strength) for c in range(3)])


def fit_luts(
    frames: Sequence[np.ndarray], radius: int = RADIUS, strength: float = DEFAULT_STRENGTH
) -> np.ndarray:
    """Per-frame R, G, B LUTs of shape ``(N, 3, 256)`` against the median window.

    Frame i is fitted against the median of a window of ``2 * radius + 1`` frames that shifts
    inward at both ends and is not shortened (all frames when there are fewer). ``strength``
    is a percentage.
    """
    if not len(frames):
        raise ValueError("frames must not be empty")
    if radius < RADIUS_MIN:
        raise ValueError("radius must not be negative")
    if not STRENGTH_MIN <= strength <= STRENGTH_MAX:
        raise ValueError("strength must be within 0-100")
    n = len(frames)
    luts = np.empty((n, 3, 256))
    for i in range(n):
        lo, hi = window_bounds(i, n, radius)
        luts[i] = fit_lut(frames[lo:hi], i - lo, strength)
    return luts


def apply_lut(image: np.ndarray, lut: np.ndarray) -> np.ndarray:
    """Map each channel of an 8-bit RGB image of any size through one frame's ``(3, 256)`` LUT."""
    rgb = np.asarray(image)
    table = np.asarray(lut)
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("image must be an HxWx3 RGB array")
    if table.shape != (3, 256):
        raise ValueError("lut must have shape (3, 256)")
    table = np.clip(np.rint(table), 0, 255).astype(np.uint8)
    rgb = rgb.astype(np.uint8)
    return np.stack([table[c][rgb[..., c]] for c in range(3)], axis=-1)


def recheck(frames: Sequence[np.ndarray], luts: np.ndarray) -> tuple[BandScores, BandScores]:
    """VIS-R3 scores before and after each frame is passed through its own LUT (VIS-R8)."""
    after = [apply_lut(f, lut) for f, lut in zip(frames, luts, strict=True)]
    return band_scores(frames), band_scores(after)


def mean_log_brightness(
    frame: np.ndarray, region: tuple[float, float, float, float] | None = None
) -> float:
    """Mean log2 brightness (SEQ-R3 ``lum_ev``) of an 8-bit sRGB frame; NaN if no pixel is valid.

    With ``region`` (SEQ-R9, normalised x0,y0,x1,y1 of the upright picture) only that rectangle
    counts: rows ``round(y0 * H)`` to ``round(y1 * H)``, columns likewise (VIS-R2).
    """
    rgb = np.asarray(frame)
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("frame must be an HxWx3 RGB array")
    if region is not None:
        x0, y0, x1, y1 = region
        h, w = rgb.shape[:2]
        rgb = rgb[round(y0 * h) : round(y1 * h), round(x0 * w) : round(x1 * w)]
    v = rgb.astype(np.float32) / 255.0
    lin = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    return lum_ev(lin.astype(np.float32))


def brightness_curve(
    frames: Iterable[np.ndarray | None], region: tuple[float, float, float, float] | None = None
) -> np.ndarray:
    """One ``mean_log_brightness`` per frame, taking one frame at a time; None gives NaN."""
    return np.array(
        [float("nan") if f is None else mean_log_brightness(f, region) for f in frames],
        np.float64,
    )
