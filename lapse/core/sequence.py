"""Gap and stray-frame detection over capture times (SEQ-R7, SEQ-R8). No Qt, no disk I/O."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

GAP_RATIO = 0.5
WINDOW_HALF = 10
MIN_RUN = 20


@dataclass(frozen=True)
class FrameExposure:
    capture_time: float
    shutter_s: float
    aperture: float
    iso: float


@dataclass(frozen=True)
class GapReport:
    gaps: list[int]
    stray: list[int]
    suggested: tuple[int, int]


def detect_gaps(frames: Sequence[FrameExposure]) -> GapReport:
    """Gap i lies between frame i and i + 1; ``suggested`` is inclusive at both ends."""
    n = len(frames)
    if n == 0:
        raise ValueError("detect_gaps needs at least one frame")
    if n == 1:
        return GapReport(gaps=[], stray=[], suggested=(0, 0))
    t = np.array([f.capture_time for f in frames], dtype=float)
    g = np.diff(t)
    gaps = []
    for i in range(n - 1):
        m = float(np.median(g[max(0, i - WINDOW_HALF) : i + WINDOW_HALF + 1]))
        if abs(g[i] - m) > GAP_RATIO * m:
            gaps.append(i)

    runs = []
    start = 0
    for i in gaps:
        runs.append((start, i))
        start = i + 1
    runs.append((start, n - 1))

    stray = [k for a, b in runs if b - a + 1 < MIN_RUN for k in range(a, b + 1)]
    suggested = max(runs, key=lambda r: r[1] - r[0])
    return GapReport(gaps=gaps, stray=stray, suggested=suggested)
