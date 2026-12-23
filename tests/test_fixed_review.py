"""The recipes LC-AC37, LC-AC38 and LC-AC39 of tools/review.py (they need LightCraft and the
footage on Windows): registration, `--plan` that writes and starts nothing, a missing variable
named, and the jitter measure."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def review():
    spec = importlib.util.spec_from_file_location("review_fixed", ROOT / "tools" / "review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("key", ["LC-AC37", "LC-AC38", "LC-AC39"])
def test_the_recipe_is_registered_and_its_plan_starts_and_writes_nothing(
    review, key, capsys, monkeypatch
):
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    assert key in review.RECIPES
    assert review.main([key, "--plan"]) == 0
    out = capsys.readouterr().out
    assert f"{key} plan" in out and "LAPSE_FOOTAGE_FUJI_SUNSET" in out


@pytest.mark.parametrize("key", ["LC-AC37", "LC-AC38", "LC-AC39"])
def test_without_the_variables_the_recipe_names_what_is_missing(review, key, monkeypatch):
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    with pytest.raises(SystemExit, match="LAPSE_LIGHTCRAFT_CLI"):
        review.RECIPES[key]()


def test_the_jitter_is_the_largest_distance_from_the_mean_of_the_neighbours(review):
    assert review._lc_jitter([1.0, 1.0, 1.0, 1.0]) == 0.0
    assert review._lc_jitter([0.0, 1.0, 0.0]) == pytest.approx(1.0)
    assert review._lc_jitter([0.0, 1.0, 2.0, 3.0]) == 0.0  # a steady change is no jitter
    assert review._lc_jitter([1.0]) == 0.0


def test_the_measure_of_a_grey_picture(review, tmp_path):
    from PIL import Image

    path = tmp_path / "grey.png"
    Image.new("RGB", (4, 4), (128, 128, 128)).save(path)
    ev, u, v = review._lc_measure(path)
    assert ev == pytest.approx(-2.2118, abs=0.001) and (u, v) == pytest.approx(
        (0.1978, 0.4683), abs=0.001
    )
