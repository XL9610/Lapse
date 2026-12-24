"""The film's aspect ratio, pixel size and crop (EXP-R4, #290): numbers only, no Qt, no disk I/O.
`cropped_in_lightcraft` tells whether the user framed the photos in LightCraft before that.

``frame`` is the (width, height) of a rendered picture, ``preset`` the landscape resolution of
`ExportSettings.size`. "auto" is 16:9 for a picture at least as wide as tall, else 9:16.
"""

from collections.abc import Iterable, Mapping
from typing import Any

ASPECTS = ("auto", "16:9", "9:16", "1:1", "original")
_RATIOS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1)}

_UNCROPPED = {
    "flip_h": False,
    "flip_v": False,
    "geometry": {"angle": 0.0, "rect": {"x0": 0.0, "x1": 1.0, "y0": 0.0, "y1": 1.0}},
}

Size = tuple[int, int]


def cropped_in_lightcraft(settings: Iterable[Mapping[str, Any]]) -> bool:
    """Whether any of these LightCraft settings (the key frames' as read back) crops, straightens
    or mirrors the photo."""
    crops = [one.get("crop", {}) for one in settings]
    return any(
        crop.get(name, whole) != whole for crop in crops for name, whole in _UNCROPPED.items()
    )


def film_aspect(frame: Size, aspect: str) -> str:
    """The aspect ratio "auto" stands for with this frame; any other one is returned as it is."""
    if aspect != "auto":
        return aspect
    return "16:9" if frame[0] >= frame[1] else "9:16"


def film_size(frame: Size, preset: Size, aspect: str) -> Size:
    """The largest size of that aspect ratio, in even numbers, that fits inside ``preset`` (width
    and height swapped for an upright film)."""
    aspect = film_aspect(frame, aspect)
    width, height = frame if aspect == "original" else _RATIOS[aspect]
    box = preset if width >= height else preset[::-1]
    scale = min(box[0] / width, box[1] / height)
    return max(2, 2 * round(width * scale / 2)), max(2, 2 * round(height * scale / 2))


def crop_rect(frame: Size, film: Size, position: float) -> tuple[float, float, float, float]:
    """What the film keeps of the frame: (x0, y0, x1, y1) as fractions of it. The frame is scaled
    to cover the film, never stretched; ``position`` is 0 at the left or top, 1 at the right or
    bottom of what is cut."""
    scale = max(film[0] / frame[0], film[1] / frame[1])
    width, height = film[0] / (frame[0] * scale), film[1] / (frame[1] * scale)
    x0, y0 = (1 - width) * position, (1 - height) * position
    return x0, y0, x0 + width, y0 + height


def render_long_edge(frame: Size, preset: Size, aspect: str) -> int:
    """The long edge to render at: the preset's, or more for a film that stands across the frame,
    whose long edge must come out of the frame's short one without enlarging it."""
    film = film_size(frame, preset, aspect)
    if (frame[0] - frame[1]) * (film[0] - film[1]) >= 0:
        return preset[0]
    return -(-preset[0] * max(frame) // min(frame))
