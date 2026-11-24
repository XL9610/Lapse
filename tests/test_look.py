"""EXP-AC10 default look and fallback render; EXP-AC5 on real footage."""

import csv
import inspect
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from lapse.core import look
from lapse.core.look import apply_look, linear_to_srgb8, render_frame, wb_lock_gains
from lapse.core.meter import (
    _resize_linear,
    decode_frame,
    decode_linear_half,
    lum_ev,
)

WB1 = [2.0, 1.0, 1.5, 1.0]
WB2 = [2.1, 1.0, 1.45, 1.0]


def _scene():
    rng = np.random.default_rng(3)
    return rng.uniform(0.02, 0.25, (40, 60, 3)).astype(np.float32)


def test_exp_ac10_black_edge_cropped():
    h, w, m = 100, 160, 10  # raw size, margin
    full = np.zeros((h // 2, w // 2, 3), np.uint16)
    full[m // 2 : -m // 2, m // 2 : -m // 2] = 20000

    class Raw:
        camera_whitebalance = WB1
        sizes = SimpleNamespace(
            crop_left_margin=m,
            crop_top_margin=m,
            crop_width=w - 2 * m,
            crop_height=h - 2 * m,
            width=w,
            height=h,
            flip=0,
        )

        def postprocess(self, params):
            return full

    lin = decode_linear_half(Raw())
    assert lin.shape == ((h - 2 * m) // 2, (w - 2 * m) // 2, 3)
    assert lin.min() > 0.3
    assert render_frame(lin, WB1, WB1, 0.0).min() > 0


def test_exp_ac10_wb_lock():
    scene = _scene()
    # Each frame decoded with its own camera WB: scene scaled by its multipliers.
    f1 = np.clip(scene * np.array(WB1[:3], np.float32), 0, 1)
    f2 = np.clip(scene * np.array(WB2[:3], np.float32), 0, 1)
    a = render_frame(f1, WB1, WB1, 0.0)
    b = render_frame(f2, WB1, WB2, 0.0)
    assert np.abs(a.astype(int) - b.astype(int)).max() <= 1
    assert np.array_equal(a, linear_to_srgb8(apply_look(f1)))
    assert np.array_equal(wb_lock_gains(WB1, WB1), np.ones(3, np.float32))
    assert np.array_equal(wb_lock_gains(WB1, None), np.ones(3, np.float32))
    assert np.array_equal(wb_lock_gains(WB1, [0, 0, 0, 0]), np.ones(3, np.float32))


def test_exp_ac10_no_grading_arguments():
    for fn in (look.apply_look, look.render_frame):
        names = set(inspect.signature(fn).parameters)
        assert not names & {"keyframe", "keyframes", "recipe", "grade", "grading"}
    assert list(inspect.signature(render_frame).parameters) == [
        "lin",
        "locked_wb",
        "frame_wb",
        "corr",
    ]


def test_exp_ac10_level_matches_doubling():
    grey = np.full((8, 8, 3), 0.18, np.float32)
    up = render_frame(grey, WB1, WB1, 1.0)
    base = render_frame(grey, WB1, WB1, 0.0)
    assert up.mean() > base.mean()
    assert np.array_equal(up, linear_to_srgb8(apply_look(grey * 2.0)))


def test_exp_ac10_flicker():
    scene = _scene()
    outs = []
    for i in range(6):
        wb = [2.0 + 0.01 * i, 1.0, 1.5 - 0.01 * i, 1.0]
        frame = np.clip(scene * np.array(wb[:3], np.float32), 0, 1)
        outs.append(render_frame(frame, WB1, wb, 0.0))
    evs = [lum_ev(_srgb8_to_linear(o)) for o in outs]
    assert np.abs(np.diff(evs)).max() <= 0.02


def _srgb8_to_linear(img):
    x = img.astype(np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(np.float32)


def test_look_curve_is_intact():
    ys = np.linspace(0.0, 1.0, 1001, dtype=np.float32)
    grey = np.repeat(ys[:, None, None], 3, axis=2)
    out = apply_look(grey)
    assert out[0].max() == 0.0
    assert out.min() >= 0.0 and out.max() <= 1.0
    assert np.all(np.diff(out[:, 0, 1]) >= -1e-6)
    assert abs(float(out[-1, 0, 1]) - 1.0) <= 1 / 255


def test_look_does_not_modify_input():
    scene = _scene()
    before = scene.copy()
    apply_look(scene, np.array([1.1, 1, 0.9], np.float32), 0.5)
    assert np.array_equal(scene, before)


@pytest.mark.footage
def test_exp_ac5_real_arw_no_black_edge(fixtures_dir):
    folder = Path(os.environ["LAPSE_FOOTAGE_FUJI_SUNSET"])
    with open(fixtures_dir / "footage" / "fuji_sunset" / "frames.csv", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if 500 <= int(r["index"]) <= 529]
    assert len(rows) == 30
    locked = None
    evs = []
    for row in rows:
        lin, wb = decode_frame(folder / row["file"])
        locked = locked or wb
        out = render_frame(_resize_linear(lin, 1080), locked, wb, 0.0)
        # A black edge is a clean band of pure zero on the outermost line.
        # A dark but varying edge (tree silhouette) is real picture.
        for edge in (out[0], out[-1], out[:, 0], out[:, -1]):
            assert (edge == 0).all(axis=-1).mean() < 0.99, row["file"]
        evs.append(lum_ev(_srgb8_to_linear(out)))
    assert np.abs(np.diff(evs)).max() <= 0.02
