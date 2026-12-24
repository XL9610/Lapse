"""Level: confirmed exposure steps plus a smoothed scene trend (TR-R5, TR-R6, TR-R7).

Level is the only exposure correction layer. No Qt, no disk I/O.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import savgol_filter

WINDOW = 31
ORDER = 2
NOISE_FLOOR = 0.08
STEP_FRACTION = 0.35
PERSIST = 3


@dataclass(frozen=True)
class LevelResult:
    corr: np.ndarray
    target: np.ndarray
    filled: np.ndarray


def confirmed_steps(
    lum: Sequence[float] | np.ndarray,
    exposure: Sequence[float] | np.ndarray,
    valid: Sequence[bool] | np.ndarray | None = None,
) -> np.ndarray:
    """Cumulative EV of the EXIF changes that the pixels confirm, per frame.

    A change counts only when the jump at it and the median offset over the next
    ``PERSIST`` frames both follow the EXIF direction by at least the threshold.
    The height is capped by the EXIF change. Frames not ``valid`` are never evidence.
    """
    lum = np.asarray(lum, dtype=float)
    exp = np.asarray(exposure, dtype=float)
    ok = np.ones(len(lum), dtype=bool) if valid is None else np.asarray(valid, dtype=bool)
    if exp.shape != lum.shape or ok.shape != lum.shape:
        raise ValueError("exposure and valid must align with lum")
    delta = np.diff(exp)
    changes = np.flatnonzero(np.abs(delta) > 1e-6) + 1
    jumps = np.diff(lum)
    measured = np.zeros_like(lum)
    for i in changes:
        if i < PERSIST or i + PERSIST - 1 >= len(lum):
            continue
        if not ok[i - 1 : i + PERSIST].all():
            continue
        neighbor = np.arange(max(0, i - 5), min(len(jumps), i + 4))
        neighbor = neighbor[~np.isin(neighbor + 1, changes)]
        neighbor = neighbor[ok[neighbor] & ok[neighbor + 1]]
        if not len(neighbor):
            continue
        slope = float(np.median(jumps[neighbor]))
        nominal = float(delta[i - 1])
        sign = np.sign(nominal)
        instant = float(jumps[i - 1] - slope) * sign
        predicted = lum[i - 1] + slope * np.arange(1, PERSIST + 1)
        sustained = float(np.median(lum[i : i + PERSIST] - predicted)) * sign
        threshold = max(NOISE_FLOOR, STEP_FRACTION * abs(nominal))
        if instant >= threshold and sustained >= threshold:
            measured[i] = sign * min(instant, sustained, abs(nominal))
    return np.cumsum(measured)


def level(lum: Sequence[float] | np.ndarray, exposure: Sequence[float] | np.ndarray) -> LevelResult:
    """``corr`` per frame so that ``lum + corr`` follows the smoothed target.

    Non-finite ``lum`` or ``exposure`` is filled by interpolation and flagged in
    ``filled``; those frames still get a ``corr``. With no finite ``exposure`` at all it is taken
    as constant: no steps, every frame is flagged.
    """
    lum = np.asarray(lum, dtype=float)
    exp = np.asarray(exposure, dtype=float)
    if lum.ndim != 1 or lum.shape != exp.shape or not len(lum):
        raise ValueError("lum and exposure must be 1-D arrays of the same non-zero length")
    finite = np.isfinite(lum)
    known = np.isfinite(exp)
    if not finite.any():
        raise ValueError("lum must have at least one finite value")
    n = len(lum)
    positions = np.arange(n)
    values = np.interp(positions, positions[finite], lum[finite])
    exp = np.interp(positions, positions[known], exp[known]) if known.any() else np.zeros(n)
    filled = ~(finite & known)
    steps = confirmed_steps(values, exp, valid=~filled)
    scene = values - steps
    width = min(WINDOW, n if n % 2 else n - 1)
    trend = (
        savgol_filter(scene, width, min(ORDER, width - 1), mode="interp")
        if width >= 3
        else scene.copy()
    )
    at = np.flatnonzero(np.abs(np.diff(steps)) > 1e-6) + 1
    if len(at):
        sigma = float(np.median(np.diff(at))) if len(at) > 1 else max(1.0, width / 2)
        smooth = gaussian_filter1d(steps, sigma, mode="nearest")
    else:
        smooth = steps
    target = trend + smooth
    return LevelResult(corr=target - values, target=target, filled=filled)
