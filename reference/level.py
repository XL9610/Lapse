"""One exposure correction from pre-tone luminance and camera settings."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import savgol_filter

from .importer import shutter_seconds


def exposure_curve(frames):
    """Absolute camera exposure relative to frame 0, in EV."""
    values = []
    for frame in frames:
        shutter = shutter_seconds(frame.shutter)
        iso, aperture = float(frame.iso), float(frame.aperture)
        if shutter is None or shutter <= 0 or iso <= 0 or aperture <= 0:
            raise ValueError(f"Incomplete exposure metadata for {frame.path}")
        values.append(np.log2(shutter * iso / aperture ** 2))
    values = np.asarray(values, dtype=float)
    return values - values[0] if values.size else values


def observed_exposure(luminance, exposure, valid_mask=None):
    """Use EXIF steps only when a matching, persistent pixel jump is visible.

    EXIF can quantize an automatically adjusted exposure: in that case the
    nominal change is not a step in the actual image. A step is admitted only
    when its local jump and the following three-frame offset share the EXIF
    direction and exceed both the noise floor and a fraction of the nominal
    step. Unconfirmed steps, including those too near the end to establish
    persistence, contribute nothing. The retained height is measured from
    pixels and capped by the nominal EXIF height.
    """
    lum = np.asarray(luminance, dtype=float)
    exp = np.asarray(exposure, dtype=float)
    valid = (np.ones(len(lum), dtype=bool) if valid_mask is None
             else np.asarray(valid_mask, dtype=bool))
    if valid.shape != lum.shape:
        raise ValueError("valid_mask must align with luminance")
    delta = np.diff(exp)
    changes = np.flatnonzero(np.abs(delta) > 1e-6) + 1
    jumps = np.diff(lum)
    measured = np.zeros_like(lum)
    for i in changes:
        if i < 3 or i + 2 >= len(lum):
            continue
        # An interpolated missing measurement is never evidence for a step.
        if not valid[i - 1:i + 3].all():
            continue
        lo, hi = max(0, i - 5), min(len(jumps), i + 4)
        neighbor = np.arange(lo, hi)
        neighbor = neighbor[~np.isin(neighbor + 1, changes)]
        neighbor = neighbor[valid[neighbor] & valid[neighbor + 1]]
        if not len(neighbor):
            continue
        slope = float(np.median(jumps[neighbor]))
        nominal = float(delta[i - 1])
        sign = np.sign(nominal)
        instant = float(jumps[i - 1] - slope) * sign
        predicted = lum[i - 1] + slope * np.arange(1, 4)
        sustained = float(np.median(lum[i:i + 3] - predicted)) * sign
        threshold = max(0.08, 0.35 * abs(nominal))
        if instant >= threshold and sustained >= threshold:
            measured[i] = sign * min(instant, sustained, abs(nominal))
    return np.cumsum(measured)


def level(luminance, exposure, window=31, step_sigma=None, valid_mask=None):
    """Return (correction, target); exposure and luminance are EV arrays.

    Subtract only pixel-confirmed exposure steps before smoothing the scene;
    independently smooth those confirmed steps. Neither a second deflicker
    layer nor HG is composed with this result.
    """
    lum = np.asarray(luminance, dtype=float)
    exp = np.asarray(exposure, dtype=float)
    if lum.ndim != 1 or lum.shape != exp.shape or not len(lum):
        raise ValueError("luminance and exposure must be equal nonempty arrays")
    if not np.isfinite(lum).all() or not np.isfinite(exp).all():
        raise ValueError("luminance and exposure must be finite")
    width = min(int(window), len(lum) if len(lum) % 2 else len(lum) - 1)
    exp = observed_exposure(lum, exp, valid_mask=valid_mask)
    scene = lum - exp
    trend = savgol_filter(scene, width, min(2, width - 1), mode="interp") if width >= 3 else scene.copy()
    steps = np.flatnonzero(np.abs(np.diff(exp)) > 1e-6) + 1
    if step_sigma is None:
        step_sigma = float(np.median(np.diff(steps))) if len(steps) > 1 else max(1.0, width / 2)
    smooth_exposure = (gaussian_filter1d(exp, float(step_sigma), mode="nearest")
                       if len(steps) else exp)
    target = trend + smooth_exposure
    return target - lum, target
