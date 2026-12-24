"""Per-frame metering of ARW files: ``lum`` in EV, NaN when undecodable (SEQ-R3), and the
metering grid and reference region (SEQ-R9).

No Qt, no disk writes.
"""

import math

import numpy as np
import rawpy
from PIL import Image

from lapse.core.text import text

METER_MAX_SIDE = 1024
GRID_LONG = 48
GRID_SHORT = 32

_WEIGHTS = np.array([0.2126, 0.7152, 0.0722], np.float32)
_UNITY_WB = [1.0, 1.0, 1.0, 1.0]


def _params(has_camera_wb: bool, half_size: bool = True) -> rawpy.Params:
    """Fixed decode (half size or full); camera WB when recorded, else unity, never auto WB."""
    return rawpy.Params(
        demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD,
        half_size=half_size,
        four_color_rgb=False,
        fbdd_noise_reduction=rawpy.FBDDNoiseReductionMode.Off,
        output_color=rawpy.ColorSpace.sRGB,
        output_bps=16,
        no_auto_bright=True,
        bright=1.0,
        no_auto_scale=False,
        gamma=(1.0, 1.0),
        highlight_mode=rawpy.HighlightMode.Clip,
        exp_shift=None,
        exp_preserve_highlights=0.0,
        adjust_maximum_thr=0.0,
        use_camera_wb=has_camera_wb,
        user_wb=None if has_camera_wb else list(_UNITY_WB),
    )


def decode_linear(raw, half_size: bool = True) -> np.ndarray:
    """Float32 linear sRGB in [0, 1], cropped to the active sensor area; half size or full."""
    has_camera_wb = bool(raw.camera_whitebalance[0] > 0.00001)
    sizes = raw.sizes
    left = int(sizes.crop_left_margin)
    top = int(sizes.crop_top_margin)
    width = int(sizes.crop_width)
    height = int(sizes.crop_height)
    raw_width = int(sizes.width)
    raw_height = int(sizes.height)
    flip = int(sizes.flip)
    rgb16 = raw.postprocess(_params(has_camera_wb, half_size))
    # crop_* is the active rectangle before LibRaw applies the flip.
    if flip == 3:
        left, top = raw_width - left - width, raw_height - top - height
    elif flip == 5:
        left, top, width, height = top, raw_width - left - width, height, width
    elif flip == 6:
        left, top, width, height = raw_height - top - height, left, height, width
    elif flip == 2:
        left = raw_width - left - width
    elif flip == 4:
        top = raw_height - top - height
    if half_size:
        left, top, width, height = left // 2, top // 2, width // 2, height // 2
    if width > 0 and height > 0:
        right = min(rgb16.shape[1], left + width)
        bottom = min(rgb16.shape[0], top + height)
        rgb16 = rgb16[top:bottom, left:right]
    return rgb16.astype(np.float32) / 65535.0


def decode_linear_half(raw) -> np.ndarray:
    """Half-size float32 linear sRGB in [0, 1], cropped to the active sensor area."""
    return decode_linear(raw, True)


def _resize_linear(lin: np.ndarray, max_side: int) -> np.ndarray:
    """Per-channel Lanczos in linear light to a long edge of ``max_side``; never upscales."""
    lin = np.asarray(lin, dtype=np.float32)
    h, w = lin.shape[:2]
    scale = min(1.0, float(max_side) / max(h, w, 1))
    if scale >= 1.0:
        return lin
    return _resize_to(lin, (max(1, round(w * scale)), max(1, round(h * scale))))


def resize_to_long_edge(lin: np.ndarray, long_edge: int) -> np.ndarray:
    """Per-channel Lanczos in linear light to exactly ``long_edge`` on the long side, aspect kept;
    a smaller image is upscaled."""
    lin = np.asarray(lin, dtype=np.float32)
    h, w = lin.shape[:2]
    scale = float(long_edge) / max(h, w, 1)
    size = (
        (long_edge, max(1, round(h * scale))) if w >= h else (max(1, round(w * scale)), long_edge)
    )
    return lin if size == (w, h) else _resize_to(lin, size)


def _resize_to(lin: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    channels = [
        np.asarray(
            Image.fromarray(np.ascontiguousarray(lin[..., c]), mode="F").resize(
                size, Image.LANCZOS
            ),
            dtype=np.float32,
        )
        for c in range(lin.shape[2])
    ]
    return np.clip(np.stack(channels, axis=-1), 0.0, 1.0)


def lum_ev(lin: np.ndarray) -> float:
    """Log2 mean luminance of the 1024 px linear image, ignoring black and clipped pixels."""
    return _lum_of(_resize_linear(lin, METER_MAX_SIDE))


def _lum_of(small: np.ndarray) -> float:
    y = small @ _WEIGHTS
    valid = y[(y > 1e-5) & (y < 0.98)]
    return float(np.mean(np.log2(valid))) if valid.size else float("nan")


def grid_shape(height: int, width: int) -> tuple[int, int]:
    """(rows, columns) of the metering grid: 48 cells on the long side, 32 on the short side."""
    return (GRID_SHORT, GRID_LONG) if width >= height else (GRID_LONG, GRID_SHORT)


def _lines(side: int, cells: int) -> np.ndarray:
    return np.array([round(k * side / cells) for k in range(cells + 1)])


def meter_lum_grid(lin: np.ndarray) -> tuple[float, np.ndarray]:
    """`lum_ev` and `meter_grid` of ``lin`` from one 1024 px resize."""
    small = _resize_linear(lin, METER_MAX_SIDE)
    return _lum_of(small), _grid_of(small)


def meter_grid(lin: np.ndarray) -> np.ndarray:
    """Per cell the sum of ``log2(y)`` and the count of valid pixels (SEQ-R9).

    Shape ``(2, rows, cols)``, float32: ``[0]`` sums, ``[1]`` counts (summed in float64, then
    stored as float32). ``y`` and the validity test are those of `lum_ev`; the cell lines are
    ``round(k * side / cells)``.
    """
    return _grid_of(_resize_linear(lin, METER_MAX_SIDE))


def _grid_of(small: np.ndarray) -> np.ndarray:
    y = (small @ _WEIGHTS).astype(np.float64)
    valid = (y > 1e-5) & (y < 0.98)
    logs = np.where(valid, np.log2(np.where(valid, y, 1.0)), 0.0)
    rows, cols = grid_shape(*y.shape)
    ys, xs = _lines(y.shape[0], rows), _lines(y.shape[1], cols)
    grid = np.zeros((2, rows, cols))
    for layer, values in enumerate((logs, valid.astype(np.float64))):
        for r in range(rows):
            band = np.concatenate(([0.0], np.cumsum(values[ys[r] : ys[r + 1]].sum(axis=0))))
            grid[layer, r] = band[xs[1:]] - band[xs[:-1]]
    return grid.astype(np.float32)


def _cells(region: tuple[float, float, float, float], rows: int, cols: int) -> tuple[int, ...]:
    x0, y0, x1, y1 = region
    return tuple(
        math.floor(c * n + 0.5) for c, n in ((x0, cols), (y0, rows), (x1, cols), (y1, rows))
    )


def align_region(
    region: tuple[float, float, float, float], rows: int, cols: int
) -> tuple[float, float, float, float]:
    """Snap each edge to the nearest grid line and return it as ``k / cells``.

    Raises `ValueError` for a box outside 0..1, an empty or inverted box, or one smaller than 2 x 2
    cells after snapping.
    """
    values = tuple(region)
    if len(values) != 4 or not all(math.isfinite(v) for v in values):
        raise ValueError(text("meter.region_four"))
    if not all(0.0 <= v <= 1.0 for v in values):
        raise ValueError(text("meter.region_outside", region=str(values)))
    x0, y0, x1, y1 = values
    if x0 >= x1 or y0 >= y1:
        raise ValueError(text("meter.region_inverted", region=str(values)))
    c0, r0, c1, r1 = _cells(values, rows, cols)
    if c1 - c0 < 2 or r1 - r0 < 2:
        raise ValueError(text("meter.region_small", region=str(values), cols=cols, rows=rows))
    return c0 / cols, r0 / rows, c1 / cols, r1 / rows


def region_lum(grid: np.ndarray, region: tuple[float, float, float, float]) -> float:
    """``lum`` of the cells inside ``region`` of one frame's grid; NaN without a valid pixel."""
    _, rows, cols = grid.shape
    c0, r0, c1, r1 = _cells(region, rows, cols)
    count = float(grid[1, r0:r1, c0:c1].sum(dtype=np.float64))
    return float(grid[0, r0:r1, c0:c1].sum(dtype=np.float64) / count) if count > 0 else float("nan")


def camera_wb(raw) -> list[float] | None:
    """The frame's camera WB multipliers, or None when none is recorded."""
    wb = [float(v) for v in raw.camera_whitebalance]
    return wb if wb[0] > 0.00001 else None


def decode_frame(path) -> tuple[np.ndarray, list[float] | None]:
    """One ``rawpy.imread`` and one decode: the linear image and its camera WB."""
    with rawpy.imread(str(path)) as raw:
        return decode_linear_half(raw), camera_wb(raw)


def meter_frame(path) -> float:
    """``lum`` of one ARW; NaN on any failure, never raises."""
    try:
        with rawpy.imread(str(path)) as raw:
            return lum_ev(decode_linear_half(raw))
    except Exception:
        return float("nan")
