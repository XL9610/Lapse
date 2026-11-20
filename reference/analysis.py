"""Luminance analysis — E05.

Fills Frame.lum: a per-frame log2 linear-light luminance (EV/stops).
Luminance comes from PIXELS (scene light), NOT EXIF (camera settings) — those are
two independent signals, kept separate in the model (Frame.lum vs shutter/iso/aperture).
"""

import numpy as np


def srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    """sRGB uint8 (H,W,3) -> linear light float32 in [0,1]."""
    x = rgb.astype(np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(x: np.ndarray) -> np.ndarray:
    """Linear light in [0,1] -> sRGB encoding (output transfer function)."""
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1.0 / 2.4) - 0.055)


_SRGB_ICC = None


def srgb_icc_bytes() -> bytes:
    """sRGB IEC61966-2.1 ICC profile bytes (Pillow's built-in, cached).

    Embedded into every JPEG/TIFF output as explicit color-space metadata.
    """
    global _SRGB_ICC
    if _SRGB_ICC is None:
        from PIL import ImageCms
        _SRGB_ICC = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    return _SRGB_ICC


def _ev_from_linear(lin: np.ndarray, lo: float, hi: float) -> float:
    """Shared core: linear light -> Rec.709 luminance -> trimmed mean -> log2 EV."""
    y = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
    y = y.ravel()
    y = y[y > 0]  # drop pure black (log2(0) undefined)
    if y.size == 0:
        return float("nan")  # no valid measurement (all-black frame) — not -inf
    lo_v, hi_v = np.quantile(y, [lo, hi])
    y = y[(y >= lo_v) & (y <= hi_v)]
    return float(np.log2(np.mean(y)))


def luminance_ev(rgb: np.ndarray, lo: float = 0.02, hi: float = 0.98) -> float:
    """Robust log2 luminance (EV) of an sRGB-encoded RGB image.

    Linear light -> Rec.709 luminance -> trim extreme dark/bright pixels
    (lo..hi quantiles) -> mean -> log2.
    """
    return _ev_from_linear(srgb_to_linear(rgb), lo, hi)


def luminance_ev_linear(lin: np.ndarray, lo: float = 0.02, hi: float = 0.98) -> float:
    """Same EV semantics, input ALREADY in linear light (RAW decode path).

    Exists so the RAW pipeline (decode_linear) is never pushed through a
    double sRGB transfer function: luminance_ev(linear_to_srgb(lin)) would
    encode and then decode again. Identical math to luminance_ev otherwise.
    """
    return _ev_from_linear(lin, lo, hi)


def luminance_ev_log_linear(lin: np.ndarray) -> float:
    """Mean log luminance in pre-tone linear light, excluding clipped pixels."""
    y = lin @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    valid = y[(y > 1e-5) & (y < 0.98)]
    return float(np.mean(np.log2(valid))) if valid.size else float("nan")


def luminance_ev_roi(rgb: np.ndarray, roi=None, lo: float = 0.02, hi: float = 0.98) -> float:
    """Luminance over a region of interest (roi=(x0,y0,x1,y1); None = full frame)."""
    if roi is not None:
        x0, y0, x1, y1 = roi
        rgb = rgb[y0:y1, x0:x1]
    return luminance_ev(rgb, lo, hi)


def demo() -> None:
    dark = np.full((64, 64, 3), 64, np.uint8)
    mid = np.full((64, 64, 3), 128, np.uint8)
    bright = np.full((64, 64, 3), 175, np.uint8)  # sRGB 175 ≈ +1 EV over 128

    ev_dark, ev_mid, ev_bright = (luminance_ev(x) for x in (dark, mid, bright))
    assert ev_bright > ev_mid > ev_dark, "monotonicity"

    diff = ev_bright - ev_mid
    assert abs(diff - 1.0) < 0.02, f"expected ~+1 EV, got {diff:.3f}"

    noisy = mid.copy()
    noisy[:8, :8] = 255
    noisy[8:16, 8:16] = 0
    shift = abs(luminance_ev(noisy) - ev_mid)
    assert shift < 0.05, f"robustness: extreme pixels shifted EV by {shift:.3f}"

    roi = luminance_ev_roi(bright, roi=(16, 16, 48, 48))
    assert abs(roi - ev_bright) < 0.01

    # transfer-function round-trip: linear -> sRGB -> linear is identity
    lin = srgb_to_linear(mid)
    assert np.max(np.abs(srgb_to_linear((linear_to_srgb(lin) * 255).astype(np.uint8))
                         - lin)) < 1e-4

    print(f"luminance OK: EV(64)={ev_dark:.2f}  EV(128)={ev_mid:.2f}  EV(175)={ev_bright:.2f}  "
          f"(+1EV diff={diff:.3f}, robust shift={shift:.4f})")


if __name__ == "__main__":
    demo()
