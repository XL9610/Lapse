"""The fixed default look: WB lock, level correction and the base tone curve (SEQ-R4, EXP-R8).

Pure numpy, no Qt, no disk I/O. Takes no keyframe, recipe or grading argument.
"""

import numpy as np

_WEIGHTS = np.array([0.2126, 0.7152, 0.0722], np.float32)
_WHITE_X = 2.0**0.6


def _aces(x):
    return x * (2.51 * x + 0.03) / (x * (2.43 * x + 0.59) + 0.14)


def wb_lock_gains(locked_wb, frame_wb) -> np.ndarray:
    """Linear RGB gains ``locked_wb / frame_wb`` with green 1; unit gains without a usable WB."""
    unit = np.ones(3, np.float32)
    if locked_wb is None or frame_wb is None:
        return unit
    locked = np.asarray(locked_wb, np.float64)
    frame = np.asarray(frame_wb, np.float64)
    if locked.size < 3 or frame.size < 3 or locked[0] <= 0.00001 or frame[0] <= 0.00001:
        return unit
    if locked[1] <= 0 or frame[1] <= 0 or locked[2] <= 0 or frame[2] <= 0:
        return unit
    gains = (locked[:3] / locked[1]) / (frame[:3] / frame[1])
    return gains.astype(np.float32)


def apply_look(lin, wb_gains=None, corr: float = 0.0) -> np.ndarray:
    """Default look on float32 linear RGB in [0, 1]; display-referred float32 in [0, 1].

    ``wb_gains`` multiply per channel, ``corr`` (EV) multiplies by ``2**corr`` before the curve.
    """
    out = np.array(lin, dtype=np.float32, copy=True)
    if wb_gains is not None:
        out *= np.asarray(wb_gains, np.float32)
        np.clip(out, 0.0, 1.0, out=out)
    out *= np.float32(2.0 ** float(corr))
    y = out @ _WEIGHTS
    x = np.maximum(y, 0.0) * np.float32(_WHITE_X)
    mapped = _aces(x)
    # Join the curve smoothly to display white, as the reference does.
    t = np.clip((y - 0.7) / 0.3, 0.0, 1.0)
    mapped += np.float32(1.0 - _aces(_WHITE_X)) * t * t * (3.0 - 2.0 * t)
    scale = np.divide(mapped, np.maximum(y, 1e-8), out=np.zeros_like(mapped), where=y > 0)
    out *= scale[..., None]
    gray = (out @ _WEIGHTS)[..., None]
    out = gray + np.float32(1.15) * (out - gray)
    return np.clip(out, 0.0, 1.0)


def linear_to_srgb8(x) -> np.ndarray:
    """Linear light in [0, 1] to sRGB-encoded uint8."""
    x = np.clip(np.asarray(x, np.float64), 0.0, 1.0)
    enc = np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1.0 / 2.4) - 0.055)
    return (enc * 255.0 + 0.5).astype(np.uint8)


def render_frame(lin, locked_wb, frame_wb, corr: float) -> np.ndarray:
    """Fallback render of one frame: default look plus level correction, uint8 sRGB."""
    return linear_to_srgb8(apply_look(lin, wb_lock_gains(locked_wb, frame_wb), corr))
