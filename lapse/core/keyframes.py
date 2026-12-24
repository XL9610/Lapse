"""Keyframes: suggestions from cumulative luminance change (KF-R1) and the file-name keyed
model resolved against the clip range (KF-R3, KF-R4, KF-R5). No Qt, no disk I/O."""

import copy
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from scipy.signal import savgol_filter

from lapse.core.transition import interpolate, interpolator

WINDOW = 31
ORDER = 2
EV_PER_KEYFRAME = 2.0


def suggest_keyframes(lum: Sequence[float] | np.ndarray, first: int, last: int) -> list[int]:
    """Absolute indices into ``lum``, ascending and unique; ``first..last`` is inclusive.

    Values outside the range are ignored and may be NaN. Duplicate positions collapse,
    so the list can be shorter than K. Non-finite values inside the range are filled by
    interpolation, ends taking the nearest valid value (KF-R1 step 0); with fewer than 2
    valid values only the range ends are returned.
    """
    values = np.asarray(lum, dtype=float)
    if values.ndim != 1:
        raise ValueError("lum must be 1-D")
    if not (0 <= first <= last < len(values)):
        raise ValueError("range must satisfy 0 <= first <= last < len(lum)")
    raw = values[first : last + 1]
    finite = np.isfinite(raw)
    if finite.sum() < 2:
        return sorted({first, last})
    frames = np.arange(len(raw))
    raw = np.interp(frames, frames[finite], raw[finite])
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


def suggested_keyframes(
    names: Sequence[str], lum: Sequence[float] | np.ndarray, first: int, last: int
) -> dict[str, dict]:
    """The KF-R1 suggestion as a keyframe model: the file names of `suggest_keyframes`, each
    without grading. The one place both `lapse run` and the window turn a suggestion into keys."""
    return {names[i]: {} for i in suggest_keyframes(lum, first, last)}


@dataclass(frozen=True)
class ResolvedKeyframe:
    """A keyframe's place in the current sequence; ``position`` is None when its file is missing."""

    name: str
    position: int | None
    in_range: bool


def _index(names: Sequence[str], first: int, last: int) -> dict[str, int]:
    if not (0 <= first <= last < len(names)):
        raise ValueError("range must satisfy 0 <= first <= last < len(names)")
    index = {name: i for i, name in enumerate(names)}
    if len(index) != len(names):
        raise ValueError("names must be unique")
    return index


def resolve_keyframes(
    keyframes: Mapping[str, Mapping], names: Sequence[str], first: int, last: int
) -> list[ResolvedKeyframe]:
    """One entry per keyframe: resolved ones by ascending position, then missing ones by name.

    Keyframes keyed by RAW file name; ``first..last`` is inclusive. Nothing is dropped. A name
    matches exactly first; only without one does it match ignoring case, and only when exactly one
    photo does (a file renamed in case only on Windows keeps its stored spelling). ``name`` stays
    the stored spelling.
    """
    index = _index(names, first, last)
    folded: dict[str, list[int]] = {}
    for name, i in index.items():
        folded.setdefault(name.casefold(), []).append(i)

    def find(name: str) -> int | None:
        if name in index:
            return index[name]
        same = folded.get(name.casefold(), [])
        return same[0] if len(same) == 1 else None  # a case-only match needs exactly one photo

    found = {n: find(n) for n in keyframes}
    resolved = sorted((p, n) for n, p in found.items() if p is not None)
    missing = sorted(n for n, p in found.items() if p is None)
    return [ResolvedKeyframe(n, p, first <= p <= last) for p, n in resolved] + [
        ResolvedKeyframe(n, None, False) for n in missing
    ]


def transition_keys(
    keyframes: Mapping[str, Mapping], names: Sequence[str], first: int, last: int
) -> list[tuple[int, Mapping]]:
    """``(position, params)`` of the in-range keyframes, ascending, as ``interpolate`` takes.
    One with empty params was never graded and takes no part (KF-R6)."""
    return [
        (k.position, keyframes[k.name])
        for k in resolve_keyframes(keyframes, names, first, last)
        if k.in_range and keyframes[k.name]
    ]


def frame_params(
    keyframes: Mapping[str, Mapping],
    names: Sequence[str],
    first: int,
    last: int,
    base: Mapping,
    curve: str = "linear",
) -> list[dict]:
    """Params of frames ``first..last``; ``base`` everywhere when no keyframe takes part."""
    keys = transition_keys(keyframes, names, first, last)
    if not keys:
        return [copy.deepcopy(dict(base)) for _ in range(first, last + 1)]
    if curve == "linear":
        return [interpolate(keys, p) for p in range(first, last + 1)]
    at = interpolator(keys, curve)  # one fit per parameter for all frames
    return [at(p) for p in range(first, last + 1)]
