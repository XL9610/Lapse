"""Parameters between keyframes (TR-R1, TR-R2) and level correction (TR-R4). No Qt, no disk I/O."""

import bisect
import copy
import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
from scipy.interpolate import PchipInterpolator

CURVES = ("linear", "smooth")


def _is_num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _mix(
    a: Any, b: Any, t: float, path: str, smooth: Callable[[str], float | None] | None = None
) -> Any:
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        out = {}
        for k in list(a) + [k for k in b if k not in a]:
            if k in a and k in b:
                out[k] = _mix(a[k], b[k], t, f"{path}.{k}" if path else k, smooth)
            else:
                out[k] = copy.deepcopy(a[k] if k in a else b[k])
        return out
    if _is_num(a) and _is_num(b) and a != b:
        value = smooth(path) if smooth is not None else None
        if value is not None:
            return value
        if path == "wb.temp" and a > 0 and b > 0:
            return 1 / ((1 - t) / a + t / b)  # white balance is linear in mired (1/T)
        return a + (b - a) * t
    return copy.deepcopy(a)  # strings, bools, lists, None, equal numbers: the earlier key


def _numeric_at(params: Mapping, path: str) -> float | None:
    """The number at the dotted ``path`` in ``params``, or None when absent or not a number."""
    node: Any = params
    for part in path.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return None
        node = node[part]
    return node if _is_num(node) else None


def interpolator(
    keys: Sequence[tuple[int, Mapping]], curve: str = "linear"
) -> Callable[[int], dict]:
    """A function giving the full parameters at a position from ``(position, params)`` keyframes.

    Keyframes are ascending. Outside them the nearest one holds; one keyframe applies everywhere.
    ``curve`` is "linear" (TR-R1) or "smooth" (TR-R9: PCHIP over all keyframes per numeric
    parameter, `wb.temp` in mired); with two keyframes both give the same result. Every result is
    a fresh copy that shares nothing with ``keys``.
    """
    if curve not in CURVES:
        raise ValueError(f"curve must be one of {CURVES}, got {curve!r}")
    if not keys:
        raise ValueError("keys must not be empty")
    positions = [p for p, _ in keys]
    if any(p0 >= p1 for p0, p1 in itertools.pairwise(positions)):
        raise ValueError("keyframe positions must be strictly ascending")
    fits: dict[str, PchipInterpolator | None] = {}

    def fit(path: str) -> PchipInterpolator | None:
        if path not in fits:
            points = [(p, _numeric_at(params, path)) for p, params in keys]
            points = [(p, v) for p, v in points if v is not None]
            if path == "wb.temp" and any(v <= 0 for _, v in points):
                points = []
            if len(points) < 3:
                fits[path] = None  # two points are the linear case
            else:
                xs = np.array([p for p, _ in points], dtype=float)
                ys = np.array([v for _, v in points], dtype=float)
                fits[path] = PchipInterpolator(xs, 1 / ys if path == "wb.temp" else ys)
        return fits[path]

    def at(position: int) -> dict:
        if position <= positions[0]:
            return copy.deepcopy(dict(keys[0][1]))
        if position >= positions[-1]:
            return copy.deepcopy(dict(keys[-1][1]))
        i = bisect.bisect_right(positions, position)
        (p0, a), (p1, b) = keys[i - 1], keys[i]
        if position == p0:
            return copy.deepcopy(dict(a))

        def smooth(path: str) -> float | None:
            f = fit(path)
            if f is None:
                return None
            value = float(f(position))
            return 1 / value if path == "wb.temp" else value

        return _mix(a, b, (position - p0) / (p1 - p0), "", smooth if curve == "smooth" else None)

    return at


def interpolate(keys: Sequence[tuple[int, Mapping]], position: int, curve: str = "linear") -> dict:
    """Full parameters at ``position`` from ``(position, params)`` keyframes (`interpolator`)."""
    return interpolator(keys, curve)(position)


def apply_level(
    params: Mapping, corr: float, *, enabled: bool = True, strength: float = 100.0
) -> dict:
    """Copy of ``params`` with ``corr × strength`` added to ``light.exposure`` (TR-R4).

    ``strength`` is a percentage from 0 to 100. With level off or strength 0 the
    exposure is the interpolated value unchanged (TR-AC6). No clamp is applied.
    The result is a fresh copy that shares nothing with ``params``.
    """
    if not math.isfinite(strength) or not 0 <= strength <= 100:
        raise ValueError(f"strength must be within 0-100 (percent), got {strength}")
    out = copy.deepcopy(dict(params))
    if not enabled or strength == 0:
        return out
    if not math.isfinite(corr):
        raise ValueError(f"corr must be finite, got {corr}")
    out["light"]["exposure"] = params["light"]["exposure"] + corr * strength / 100
    return out
