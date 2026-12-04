"""LC-AC5 recipe of tools/review.py: registration, missing variables and the pixel statistics."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def review():
    spec = importlib.util.spec_from_file_location("review_lc_ac5", ROOT / "tools" / "review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_recipe_is_registered_and_names_a_missing_variable(review, monkeypatch, tmp_path):
    assert review.RECIPES["LC-AC5"] is review.lc_ac5
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    with pytest.raises(SystemExit, match="LAPSE_LIGHTCRAFT_CLI"):
        review.lc_ac5()


def test_differences_ignore_overexposed_pixels_and_measure_the_ratios(review):
    base = np.full((4, 4, 3), 100.0)
    same = review.lc_ac5_differences(base, base)
    assert same == (0.0, 0.0)
    warm = base.copy()
    warm[..., 0] = 140.0
    bright = np.zeros((4, 4), dtype=bool)
    bright[0, 0] = True
    a, b = base.copy(), warm.copy()
    b[bright] = 255.0  # overexposed in one render only: dropped from both means
    d_rg, d_bg = review.lc_ac5_differences(a, b)
    want = 2.2 * np.log2(140 / 100)
    assert d_rg == pytest.approx(want) and d_bg == pytest.approx(0.0)
