"""Per-frame luminance measurement over a real sequence (E03-B1).

Measures pre-tone pixels through the production RAW/JPEG decode stack,
resizes in linear light, then calculates log-mean luminance in EV.

Resolution policy (deliberate tradeoff):
- RAW: half_size bayer decode (~1/4 pixels). On a 61 MP frame the working
  array peaks around ~180 MB float32 RGB and is freed per frame — the whole
  sequence is never held in memory.
- Every source: downscaled to long edge <= 1024 in linear light before
  calculating the log mean, matching the validated CLI metering path.

Cancellation is cooperative (checked once per frame, so latency is bounded
by one frame decode). Unreadable frames measure as NaN — never raise.
Source files are opened read-only.
"""

import os
import tempfile

import numpy as np
from PIL import Image

from .analysis import linear_to_srgb, luminance_ev_log_linear, srgb_to_linear
from .importer import RAW_EXTS
from .raw_render import apply_recipe, decode_linear

JPEG_MAX_SIDE = 1024
BROWSE_MAX_SIDE = 1600
BROWSE_QUALITY = 88


def measure_frame(path: str, camera_wb=None) -> float:
    """Log-mean EV of one image's pixels; NaN when undecodable."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in RAW_EXTS:
            import rawpy
            with rawpy.imread(path) as raw:
                lin = decode_linear(raw, half_size=True,
                                    camera_wb=camera_wb)
        else:
            with Image.open(path) as image:
                lin = srgb_to_linear(np.asarray(image.convert("RGB")))
        # The validated level path meters the same 1024px pre-tone image used
        # for the CLI. Resize in linear light before taking the log mean.
        from .proxy import _resize_linear
        return luminance_ev_log_linear(_resize_linear(lin, JPEG_MAX_SIDE))
    except Exception:
        return float("nan")  # unreadable frame: no measurement, never a raise


def measure_and_browse(path: str, out_jpeg: str, camera_wb=None) -> float:
    """One decode: log-mean EV (as measure_frame) plus a browse JPEG at out_jpeg.

    NaN when undecodable or the JPEG cannot be written. Never raises.
    """
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in RAW_EXTS:
            import rawpy
            with rawpy.imread(path) as raw:
                lin = decode_linear(raw, half_size=True, camera_wb=camera_wb)
        else:
            with Image.open(path) as image:
                lin = srgb_to_linear(np.asarray(image.convert("RGB")))
        from .proxy import _resize_linear
        lum = luminance_ev_log_linear(_resize_linear(lin, JPEG_MAX_SIDE))
        small = _resize_linear(lin, BROWSE_MAX_SIDE)
        if ext in RAW_EXTS:
            small = apply_recipe(small, {})
        rgb8 = (linear_to_srgb(small) * 255.0 + 0.5).astype(np.uint8)
        directory = os.path.dirname(os.path.abspath(out_jpeg))
        fd, tmp = tempfile.mkstemp(prefix=".browse-", suffix=".tmp", dir=directory)
        os.close(fd)
        try:
            Image.fromarray(rgb8, "RGB").save(tmp, format="JPEG", quality=BROWSE_QUALITY)
            os.replace(tmp, out_jpeg)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return lum
    except Exception:
        return float("nan")


def measure_frames(sequence, on_progress=None, cancel=None):
    """Measure every frame by POSITION.

    Returns a list aligned with sequence.frames (NaN = unavailable), or None
    when cancelled — partial results are never returned (transactional
    commit is the caller's job). Frame.index alignment is preserved by
    construction: results[i] belongs to sequence.frames[i] whatever the
    indices.
    """
    total = len(sequence.frames)
    results = []
    for i, f in enumerate(sequence.frames, 1):
        if cancel is not None and cancel.is_set():
            return None
        results.append(
            measure_frame(f.path, camera_wb=sequence.camera_wb)
            if (f.path and os.path.exists(f.path))
            else float("nan"))
        if on_progress is not None:
            on_progress(i, total)
    return results
