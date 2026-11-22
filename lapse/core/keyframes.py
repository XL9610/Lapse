"""Suggested keyframes from cumulative luminance change (KF-R1). No Qt, no disk I/O."""

import math
from collections.abc import Sequence

import numpy as np
from scipy.signal import savgol_filter

WINDOW = 31
ORDER = 2
EV_PER_KEYFRAME = 2.0


def suggest_keyframes(lum: Sequence[float] | np.ndarray, first: int, last: int) -> list[int]:
    """Absolute indices into ``lum``, ascending and unique; ``first..last`` is inclusive.

    Values outside the range are ignored and may be NaN. Duplicate positions collapse,
    so the list can be shorter than K.
    """
    values = np.asarray(lum, dtype=float)
    if values.ndim != 1:
        raise ValueError("lum must be 1-D")
    if not (0 <= first <= last < len(values)):
        raise ValueError("range must satisfy 0 <= first <= last < len(lum)")
    raw = values[first : last + 1]
    if not np.isfinite(raw).all():
        raise ValueError("lum must be finite inside the range")
    n = len(raw)
    width = min(WINDOW, n if n % 2 else n - 1)
    smooth = savgol_filter(raw, width, ORDER, mode="interp") if width >= 3 else raw
    s = np.concatenate([[0.0], np.cumsum(np.abs(np.diff(smooth)))])
    s_total = float(s[-1])
    k_count = 1 + max(1, math.floor(s_total / EV_PER_KEYFRAME + 0.5))
    positions = {0, n - 1}
    for k in range(1, k_count - 1):
        target = k * s_total / (k_count - 1)
        positions.add(int(np.argmin(np.abs(s - target))))
    return sorted(first + p for p in positions)
