"""Parameters between keyframes (TR-R1, TR-R2). No Qt, no disk I/O."""

import bisect
import copy
import itertools
from collections.abc import Mapping, Sequence
from typing import Any


def _is_num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _mix(a: Any, b: Any, t: float, path: str) -> Any:
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        out = {}
        for k in list(a) + [k for k in b if k not in a]:
            if k in a and k in b:
                out[k] = _mix(a[k], b[k], t, f"{path}.{k}" if path else k)
            else:
                out[k] = copy.deepcopy(a[k] if k in a else b[k])
        return out
    if _is_num(a) and _is_num(b) and a != b:
        if path == "wb.temp" and a > 0 and b > 0:
            return 1 / ((1 - t) / a + t / b)  # white balance is linear in mired (1/T)
        return a + (b - a) * t
    return copy.deepcopy(a)  # strings, bools, lists, None, equal numbers: the earlier key


def interpolate(keys: Sequence[tuple[int, Mapping]], position: int) -> dict:
    """Full parameters at ``position`` from ``(position, params)`` keyframes, ascending.

    Outside the keyframes the nearest one holds; one keyframe applies everywhere.
    The result is a fresh copy that shares nothing with ``keys``.
    """
    if not keys:
        raise ValueError("keys must not be empty")
    positions = [p for p, _ in keys]
    if any(p0 >= p1 for p0, p1 in itertools.pairwise(positions)):
        raise ValueError("keyframe positions must be strictly ascending")
    if position <= positions[0]:
        return copy.deepcopy(dict(keys[0][1]))
    if position >= positions[-1]:
        return copy.deepcopy(dict(keys[-1][1]))
    i = bisect.bisect_right(positions, position)
    (p0, a), (p1, b) = keys[i - 1], keys[i]
    if position == p0:
        return copy.deepcopy(dict(a))
    return _mix(a, b, (position - p0) / (p1 - p0), "")
