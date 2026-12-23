"""Browse images (SEQ-R4): one decode shared with metering, default look, 1600 px JPEG."""

import logging
from pathlib import Path

import numpy as np
from PIL import Image

from lapse import guard
from lapse.core.look import apply_look, linear_to_srgb8, wb_lock_gains
from lapse.core.meter import _resize_linear, decode_frame, meter_lum_grid

_log = logging.getLogger(__name__)

BROWSE_MAX_SIDE = 1600
BROWSE_QUALITY = 88


def make_browse_grid(
    path, target, locked_wb, decoder=decode_frame, write_image=True
) -> tuple[float, np.ndarray | None, list[float] | None]:
    """`make_browse` that also returns the frame's metering grid (SEQ-R9) and its camera white
    balance (SEQ-R14), from the same decode.

    The grid and the white balance are None when the decode failed (the white balance also when
    the file has none). With ``write_image`` false only the metering is done and ``target`` is
    left alone.
    """
    try:
        lin, frame_wb = decoder(path)
        lum, grid = meter_lum_grid(lin)
        if write_image:
            small = _resize_linear(lin, BROWSE_MAX_SIDE)
            rgb8 = linear_to_srgb8(apply_look(small, wb_lock_gains(locked_wb, frame_wb)))
    except Exception as error:
        _log.warning("cannot decode %s: %s: %s", path, type(error).__name__, error)
        return float("nan"), None, None
    if write_image:
        target = Path(target)
        try:
            guard.make_dir(target.parent, parents=True, exist_ok=True)
            guard.save_image(
                Image.fromarray(np.ascontiguousarray(rgb8), "RGB"), target, quality=BROWSE_QUALITY
            )
        except OSError as error:
            error.metering = (lum, grid, frame_wb)  # the decode was done; the caller may keep it
            raise
    return lum, grid, frame_wb


def make_browse(path, target, locked_wb, decoder=decode_frame) -> float:
    """Write the browse JPEG of one frame to ``target`` and return its ``lum``.

    Decodes once. A decode failure gives NaN and writes nothing; never raises, except for the
    guard's refusals.
    """
    return make_browse_grid(path, target, locked_wb, decoder)[0]
