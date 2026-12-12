"""Jumps of the camera white balance inside the clip range (LC-R14, SEQ-R14).

Pure and Qt-free: no I/O. A frame's coefficient is ``c = log2(R / B)`` of its camera white
balance multipliers; each frame is compared with the nearest earlier frame that has a record.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

WB_JUMP_THRESHOLD = 0.03
WB_COMPENSATE_THRESHOLD = 0.01  # LC-R15 item 2: the places that are compensated


@dataclass(frozen=True)
class WbJump:
    frame: int  # the later frame of the two compared
    delta: float  # signed change of c


def _coefficient(wb: Sequence[float] | None) -> float | None:
    """``log2(R / B)``; None when there is no record or R or B is not a finite positive number."""
    if wb is None or len(wb) < 3:
        return None
    red, blue = float(wb[0]), float(wb[2])
    if not (math.isfinite(red) and math.isfinite(blue)) or red <= 0 or blue <= 0:
        return None
    return math.log2(red / blue)


def find_wb_jumps(
    frames: Sequence[int],
    multipliers: Sequence[Sequence[float] | None],
    threshold: float = WB_JUMP_THRESHOLD,
) -> list[WbJump]:
    """The jumps among ``frames`` (frame numbers, ascending) with their ``[R, G, B]``
    ``multipliers`` (None or NaN for a frame with no record, which is skipped): every change of
    ``c`` above ``threshold`` (`WB_JUMP_THRESHOLD`; LC-R15 uses `WB_COMPENSATE_THRESHOLD`) against
    the nearest earlier recorded frame."""
    jumps: list[WbJump] = []
    previous: float | None = None
    for frame, wb in zip(frames, multipliers, strict=True):
        c = _coefficient(wb)
        if c is None:
            continue
        if previous is not None and abs(c - previous) > threshold:
            jumps.append(WbJump(frame, c - previous))
        previous = c
    return jumps
