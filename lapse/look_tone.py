"""The merged tone curve of the fixed camera profile (spec 12 LC-R17 item 4). Pure, no I/O.

LightCraft's per-photo fit gives each photo a `CameraTone` curve of knots `(x, y)`. `merge_curves`
turns many of them into one curve of 129 points: for each of 128 values `x = 2^t` (`t` from -12
to 0) the median of `log2(y)` of the curves that are valid there (`first knot <= x <= last
knot`; when none is, of all of them), cut at 0.9995, made non-decreasing, with `(0, 0)` in front.
Where fewer than half of the curves reach, the median would jump with every curve that ends, and
past the last one nothing is measured: from there a power curve leads to white at `x = 1`, so
only what is clipped in the RAW becomes white.
"""

import math
from collections.abc import Sequence

POINTS = 128
LOW_EXPONENT = -12
CEILING = 0.9995
SLOPE_RANGE = (0.1, 16.0)
TAIL_FLOOR = 0.01

type Knots = Sequence[tuple[float, float]]


def evaluate(knots: Knots, x: float) -> float:
    """`y(x)` of one curve: linear from (0, 0) to the first knot and between knots, then the
    exponential approach to 1 after the last knot with the slope of the last two clamped."""
    points = [(0.0, 0.0), *knots]
    last_x, last_y = points[-1]
    if x > last_x:
        before_x, before_y = points[-2]
        run = last_x - before_x
        slope = (last_y - before_y) / run if run > 0 else SLOPE_RANGE[0]
        slope = min(max(slope, SLOPE_RANGE[0]), SLOPE_RANGE[1])
        remaining = 1.0 - last_y
        return 1.0 - remaining * math.exp(-(x - last_x) * slope / max(remaining, TAIL_FLOOR))
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if x <= x1:
            return y1 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return last_y


def grid() -> list[float]:
    """The 128 values `2^t`, `t` equally spaced from -12 to 0."""
    return [2.0 ** (LOW_EXPONENT * (1 - i / (POINTS - 1))) for i in range(POINTS)]


def merge_curves(curves: Sequence[Knots]) -> list[tuple[float, float]]:
    """The 129 points `(x, y)` of the merged curve; raises `ValueError` without a curve."""
    curves = [c for c in curves if c]
    if not curves:
        raise ValueError("no tone curve to merge")
    merged: list[tuple[float, float]] = [(0.0, 0.0)]
    ceiling = 0.0
    end = sorted(c[-1][0] for c in curves)[len(curves) // 2]  # half of the curves reach this far
    for x in grid():
        last_x, last_y = merged[-1]
        if x > end and last_x > 0:
            merged.append((x, min(last_y ** (math.log(x) / math.log(last_x)), CEILING)))
            continue
        valid = [c for c in curves if c[0][0] <= x <= c[-1][0]] or curves
        logs = sorted(math.log2(max(evaluate(c, x), 1e-12)) for c in valid)
        middle = len(logs) // 2
        median = logs[middle] if len(logs) % 2 else (logs[middle - 1] + logs[middle]) / 2
        ceiling = max(ceiling, min(2.0**median, CEILING))
        merged.append((x, ceiling))
    return merged


def flatten(points: Sequence[tuple[float, float]]) -> list[float]:
    """The 258 floats of `ProfileToneCurve`: x0, y0, x1, y1, ..."""
    return [value for point in points for value in point]
