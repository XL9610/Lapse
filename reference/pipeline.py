"""Sequence-level automatic exposure and render recipe composition."""

import math

import numpy as np

from .deflicker import CorrectionOverrides
from .keyframes import evaluate
from .level import exposure_curve, level


def selected_frames(sequence):
    """Frames in the inclusive trim range, in sequence order."""
    start = int(sequence.trim_in)
    end = sequence.trim_out
    end = int(end) if end is not None else None
    if end is not None and end < start:
        raise ValueError("trim_out must not precede trim_in")
    return [f for f in sequence.frames
            if f.index >= start and (end is None or f.index <= end)]


def apply_level(sequence, lum=None):
    """Measure-independent single correction, computed only inside the trim.

    `lum`, when supplied, aligns to the complete sequence by list position.
    Unmeasured or trimmed-out frames keep NaN correction. Missing exposure
    metadata disables EXIF step confirmation while preserving smoothing.
    """
    frames = sequence.frames
    values = [float(f.lum) for f in frames] if lum is None else [float(v) for v in lum]
    if len(values) != len(frames):
        raise ValueError("luminance must align with every sequence frame")
    for frame, value in zip(frames, values):
        frame.lum = value
        frame.corr = float('nan')
    included = selected_frames(sequence)
    finite = np.array([math.isfinite(f.lum) for f in included], dtype=bool)
    if not finite.any():
        return sequence
    # Preserve frame spacing around failed measurements. Only measured frames
    # receive corrections; interpolation is used solely to estimate the
    # surrounding trend without joining the two sides of a gap.
    positions = np.arange(len(included))
    sampled = np.array([f.lum for f in included], dtype=float)
    filled = np.interp(positions, positions[finite], sampled[finite])
    try:
        exposure = exposure_curve(included)
    except (ValueError, TypeError):
        exposure = np.zeros(len(included), dtype=float)
    correction, _ = level(filled, exposure, valid_mask=finite)
    for frame, value, valid in zip(included, correction, finite):
        frame.corr = float(value) if valid else float("nan")
    return sequence


def render_recipe(sequence, frame_index):
    """Compose keyed exposure and one automatic or manually overridden EV."""
    index = int(frame_index)
    frame = next((f for f in sequence.frames if f.index == index), None)
    if frame is None:
        raise KeyError(f"no frame with index {frame_index}")
    recipe = evaluate(sequence, index)
    if sequence.camera_wb is not None:
        recipe['_camera_wb'] = sequence.camera_wb
    correction = (frame.corr * float(sequence.level_strength)
                  if sequence.level_enabled and math.isfinite(frame.corr) else 0.0)
    overrides = safe_overrides(sequence)
    points = overrides['manual']
    if points and points[0][0] <= index <= points[-1][0]:
        correction = float(np.interp(index, [p[0] for p in points], [p[1] for p in points]))
    if index in overrides['locked']:
        correction = next((v for f, v in points if f == index), 0.0)
    recipe['exposure'] += correction
    return recipe


def safe_overrides(sequence):
    """The override dict, sanitized ITEM BY ITEM — malformed data never crashes
    a payload/recipe path, never silently discards valid entries, and never
    emits values JSON.parse would reject.

    recipe.json is hand-editable: a bad manual pair or a bad lock index is
    dropped alone; everything else survives.
    """
    raw = getattr(sequence, "overrides", None) or {}
    if not isinstance(raw, dict):
        raw = {}
    manual_raw = raw.get("manual")
    locked_raw = raw.get("locked")
    # nested scalars / wrong containers must fall back item-wise too — never
    # raise out of a payload/render path
    if not isinstance(manual_raw, list):
        manual_raw = []
    if not isinstance(locked_raw, list):
        locked_raw = []
    manual = []
    for pair in manual_raw:
        # each item must BE a two-element sequence first — an object like {}
        # would raise KeyError on pair[0] (review P1), and a scalar would
        # raise TypeError; both fall back item-wise
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        try:
            f, v = int(pair[0]), float(pair[1])
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(v):
            continue
        manual.append([f, v])
    manual.sort(key=lambda p: p[0])
    locked = []
    for f in locked_raw:
        try:
            locked.append(int(f))
        except (TypeError, ValueError, OverflowError):
            continue
    return {"manual": manual, "locked": sorted(set(locked))}


def _ov(sequence):
    # the CRUD path reads through the SAME sanitizer: a hand-edited garbage
    # layer is repaired by the first successful edit instead of blocking all
    # edits forever
    return CorrectionOverrides.from_dict(safe_overrides(sequence))


def _write(sequence, ov):
    sequence.overrides = ov.to_dict()


def set_manual_override(sequence, frame, ev):
    """Add/update one manual point; returns its previous value (None = none).

    Raises ValueError for a frame outside the sequence or a non-finite EV.
    """
    frame = int(frame)
    if not any(f.index == frame for f in sequence.frames):
        raise ValueError(f"frame {frame} out of range")
    ev = float(ev)
    if not math.isfinite(ev):
        raise ValueError(f"non-finite EV {ev!r}")
    ov = _ov(sequence)
    prev = ov.manual.get(frame)
    ov.manual[frame] = ev
    _write(sequence, ov)
    return prev


def remove_manual_override(sequence, frame):
    """Remove one manual point; returns its previous value (None = none)."""
    frame = int(frame)
    ov = _ov(sequence)
    prev = ov.manual.pop(frame, None)
    _write(sequence, ov)
    return prev


def set_override_lock(sequence, frame, locked):
    """Lock/unlock one frame; returns whether it was locked before."""
    frame = int(frame)
    if not any(f.index == frame for f in sequence.frames):
        raise ValueError(f"frame {frame} out of range")
    ov = _ov(sequence)
    had = frame in ov.locked
    if locked:
        ov.locked.add(frame)
    else:
        ov.locked.discard(frame)
    _write(sequence, ov)
    return had
