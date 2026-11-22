"""Gap and stray-frame detection over capture times (SEQ-R7, SEQ-R8). No Qt, no disk I/O."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

import numpy as np

GAP_RATIO = 0.5
WINDOW_HALF = 10
MIN_RUN = 20


@dataclass(frozen=True)
class FrameExposure:
    capture_time: datetime
    shutter_s: float
    aperture: float
    iso: float


@dataclass(frozen=True)
class GapReport:
    gaps: list[int]
    stray: list[int]
    suggested: tuple[int, int] | None


def detect_gaps(frames: Sequence[FrameExposure]) -> GapReport:
    """Gap i lies between frame i and i + 1; ``suggested`` is inclusive at both ends.

    ``capture_time`` is a naive local time, so intervals are plain naive differences.
    ``suggested`` is ``None`` when there are no frames.
    """
    n = len(frames)
    if n == 0:
        return GapReport(gaps=[], stray=[], suggested=None)
    if n == 1:
        return GapReport(gaps=[], stray=[], suggested=(0, 0))
    g = np.array([(b.capture_time - a.capture_time).total_seconds() for a, b in pairwise(frames)])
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

    # max() returns the earliest of several equally long runs (R7.5).
    suggested = max(runs, key=lambda r: r[1] - r[0])
    longest = suggested[1] - suggested[0] + 1
    stray = [k for a, b in runs if b - a + 1 < min(MIN_RUN, longest) for k in range(a, b + 1)]
    return GapReport(gaps=gaps, stray=stray, suggested=suggested)
