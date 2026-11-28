"""Per-frame parameters and `frames.csv` rows of the clip range (TR-R8). No Qt, no disk I/O."""

import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from lapse.core.keyframes import frame_params, resolve_keyframes
from lapse.core.level import level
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
    key_names = {k.name for k in resolve_keyframes(keyframes, names, first, last) if k.in_range}
    return [
        FrameResult(
            position,
            names[position],
            float(lum_range[i]),
            float(corr[i]),
            apply_level(params[i], float(corr[i]), enabled=level_enabled, strength=level_strength),
            names[position] in key_names,
        )
        for i, position in enumerate(range(first, last + 1))
    ]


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
