"""Browse images (SEQ-R4): one decode shared with metering, default look, 1600 px JPEG."""

from pathlib import Path

import numpy as np
from PIL import Image

from lapse import guard
from lapse.core.look import apply_look, linear_to_srgb8, wb_lock_gains
from lapse.core.meter import _resize_linear, decode_frame, lum_ev

BROWSE_MAX_SIDE = 1600
BROWSE_QUALITY = 88


def make_browse(path, target, locked_wb, decoder=decode_frame) -> float:
    """Write the browse JPEG of one frame to ``target`` and return its ``lum``.

    Decodes once. A decode failure gives NaN and writes nothing; never raises, except for the
    guard's refusals.
    """
    try:
        lin, frame_wb = decoder(path)
        lum = lum_ev(lin)
        small = _resize_linear(lin, BROWSE_MAX_SIDE)
        rgb8 = linear_to_srgb8(apply_look(small, wb_lock_gains(locked_wb, frame_wb)))
    except Exception:
        return float("nan")
    target = Path(target)
    guard.make_dir(target.parent, parents=True, exist_ok=True)
    guard.save_image(
        Image.fromarray(np.ascontiguousarray(rgb8), "RGB"), target, quality=BROWSE_QUALITY
    )
    return lum
