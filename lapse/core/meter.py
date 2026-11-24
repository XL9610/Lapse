"""Per-frame metering of ARW files: ``lum`` in EV, NaN when undecodable (SEQ-R3).

No Qt, no disk writes.
"""

import numpy as np
import rawpy
from PIL import Image

METER_MAX_SIDE = 1024

_WEIGHTS = np.array([0.2126, 0.7152, 0.0722], np.float32)
_UNITY_WB = [1.0, 1.0, 1.0, 1.0]


def _params(has_camera_wb: bool) -> rawpy.Params:
    """Fixed half-size decode; camera WB when recorded, else unity, never LibRaw auto WB."""
    return rawpy.Params(
        demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD,
        half_size=True,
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


def decode_linear_half(raw) -> np.ndarray:
    """Half-size float32 linear sRGB in [0, 1], cropped to the active sensor area."""
    has_camera_wb = bool(raw.camera_whitebalance[0] > 0.00001)
    sizes = raw.sizes
    left = int(sizes.crop_left_margin)
    top = int(sizes.crop_top_margin)
    width = int(sizes.crop_width)
    height = int(sizes.crop_height)
    raw_width = int(sizes.width)
    raw_height = int(sizes.height)
    flip = int(sizes.flip)
    rgb16 = raw.postprocess(_params(has_camera_wb))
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
    left, top, width, height = left // 2, top // 2, width // 2, height // 2
    if width > 0 and height > 0:
        right = min(rgb16.shape[1], left + width)
        bottom = min(rgb16.shape[0], top + height)
        rgb16 = rgb16[top:bottom, left:right]
    return rgb16.astype(np.float32) / 65535.0


def _resize_linear(lin: np.ndarray, max_side: int) -> np.ndarray:
    """Per-channel Lanczos in linear light to a long edge of ``max_side``; never upscales."""
    lin = np.asarray(lin, dtype=np.float32)
    h, w = lin.shape[:2]
    scale = min(1.0, float(max_side) / max(h, w, 1))
    if scale >= 1.0:
        return lin
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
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
    y = _resize_linear(lin, METER_MAX_SIDE) @ _WEIGHTS
    valid = y[(y > 1e-5) & (y < 0.98)]
    return float(np.mean(np.log2(valid))) if valid.size else float("nan")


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
