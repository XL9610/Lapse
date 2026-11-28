"""Quick preview of a frame from the ARW's embedded JPEG (SEQ-R10).

Read-only: no RAW decode, no write, no cache, no `lapse.guard`. Returns an upright RGB uint8
numpy array with the long edge at most `MAX_EDGE`, or None when there is nothing to show.
"""

import io
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image

from lapse.core.frames import read_tags

MAX_EDGE = 1600
ORIENTATION_TAG = 0x0112
TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def read_embedded_jpeg(path) -> bytes | None:
    """The JPEG preview inside the ARW, or None (a bitmap thumbnail counts as none)."""
    import rawpy

    with rawpy.imread(str(path)) as raw:
        thumb = raw.extract_thumb()
    return bytes(thumb.data) if thumb.format == rawpy.ThumbFormat.JPEG else None


def _arw_orientation(path) -> int:
    text = read_tags(path).get("Image Orientation", "")
    names = {
        "Rotated 90 CCW": 8,
        "Rotated 90 CW": 6,
        "Rotated 180": 3,
        "Mirrored horizontal": 2,
    }
    for name, value in names.items():
        if name in text:
            return value
    return 1


def read_quick_preview(
    path,
    browse_file: Path | None = None,
    *,
    thumb_reader: Callable[[Path], bytes | None] = read_embedded_jpeg,
) -> np.ndarray | None:
    """Upright RGB uint8 array, or None when the frame has no usable embedded preview."""
    try:
        if browse_file is not None and Path(browse_file).is_file():
            with Image.open(fp=browse_file) as image:
                return np.asarray(image.convert("RGB"))
        data = thumb_reader(Path(path))
        if not data:
            return None
        with Image.open(fp=io.BytesIO(data)) as image:
            image.load()
            orientation = image.getexif().get(ORIENTATION_TAG) or _arw_orientation(path)
            upright = image.convert("RGB")
        method = TRANSPOSE.get(orientation)
        if method is not None:
            upright = upright.transpose(method)
        upright.thumbnail((MAX_EDGE, MAX_EDGE))
        return np.asarray(upright)
    except Exception:
        return None
