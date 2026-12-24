"""Per-frame parameters and `frames.csv` rows of the clip range (TR-R8). No Qt, no disk I/O."""

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np

from lapse.core.keyframes import frame_params, resolve_keyframes, transition_keys
from lapse.core.level import level
from lapse.core.mask_transition import check_finite, mask_interpolator, mask_notes
from lapse.core.transition import apply_level

CSV_HEADER = ("position", "file", "lum", "corr", "exposure", "temperature", "tint", "is_keyframe")


@dataclass(frozen=True)
class FrameResult:
    """One clip-range frame: its level inputs and the complete `develop.get` parameters."""

    position: int
    file: str
    lum: float
    corr: float
    params: dict
    is_keyframe: bool


def transition_frames(
    keyframes: Mapping[str, Mapping],
    names: Sequence[str],
    lum: Sequence[float],
    exposure: Sequence[float],
    first: int,
    last: int,
    base: Mapping,
    *,
    level_enabled: bool = True,
    level_strength: float = 100.0,
    curve: str = "linear",
) -> list[FrameResult]:
    """Frames ``first..last``: interpolated params plus the level correction (TR-R2, TR-R4).

    ``level`` sees the clip-range frames only; ``lum`` and ``exposure`` cover the whole sequence.
    """
    params = frame_params(keyframes, names, first, last, base, curve)
    lum_range = np.asarray(lum, dtype=float)[first : last + 1]
    exposure_range = np.asarray(exposure, dtype=float)[first : last + 1]
    corr = level(lum_range, exposure_range).corr
    key_at = {k.position for k in resolve_keyframes(keyframes, names, first, last) if k.in_range}
    return [
        FrameResult(
            position,
            names[position],
            float(lum_range[i]),
            float(corr[i]),
            apply_level(params[i], float(corr[i]), enabled=level_enabled, strength=level_strength),
            position in key_at,
        )
        for i, position in enumerate(range(first, last + 1))
    ]


def with_mask_transition(
    frames: Sequence[FrameResult],
    keyframes: Mapping[str, Mapping],
    names: Sequence[str],
    first: int,
    last: int,
    curve: str = "linear",
) -> tuple[list[FrameResult], list[dict]]:
    """``frames`` with each frame's masks moved between the keyframes (TR-R10), and the masks
    that do not move (`mask_notes`). Only `masks` changes; with no keyframe in range, nothing.
    Raises `NonFiniteMaskNumber` for a NaN or infinite number in a mask of a keyframe."""
    keys = transition_keys(keyframes, names, first, last)
    if not keys:
        return list(frames), []
    check_finite(keys, names)
    at = mask_interpolator(keys, curve)
    moved = [replace(f, params={**f.params, "masks": at(f.position)}) for f in frames]
    return moved, mask_notes(keys, names)


def frames_csv(frames: Sequence[FrameResult]) -> str:
    """The text of `frames.csv`: the header, then one row per frame in order."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for f in frames:
        writer.writerow(
            [
                f.position,
                f.file,
                f.lum,
                f.corr,
                f.params["light"]["exposure"],
                f.params["wb"]["temp"],
                f.params["wb"]["tint"],
                "true" if f.is_keyframe else "false",
            ]
        )
    return out.getvalue()
