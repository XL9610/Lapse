"""Preview render and brightness curve: VIS-AC10, VIS-AC6 (spec 13 VIS-R1, VIS-R2)."""

import csv
import json
import math
import os
import threading
import tracemalloc
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lapse import guard
from lapse.core.project import Project
from lapse.core.transition_frames import FrameResult
from lapse.core.visual import (
    apply_lut,
    band_scores,
    brightness_curve,
    fit_luts,
    mean_log_brightness,
    recheck,
)
from lapse.deflicker import load_lut
from lapse.preview import fit_and_recheck, load_previews, preview_curve, score_previews
from lapse.render import build_frames, render_preview
from tests.footage_rules import vis_ac6_problems
from tests.test_render import BASE, Runner, make_params, make_project

THRESHOLD = 0.04


def gray(value):
    return np.full((16, 24, 3), value, np.uint8)


def linear(value):
    v = value / 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


class JpegRunner(Runner):
    """Stub CLI that writes a gray JPEG whose level rises with the frame number."""

    def make_image(self, out, file, long_edge, quality):
        number = int(Path(file).stem.split()[-1])
        Image.new("RGB", (32, 24), (60 + number * 10,) * 3).save(out, "JPEG", quality=90)


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", "/opt/lightcraft/lightcraft-cli")
    footage = tmp_path / "footage"
    footage.mkdir()
    proj = tmp_path / "proj"
    for folder in ("settings", "cache"):
        (proj / folder).mkdir(parents=True)
    (proj / "base.json").write_text(json.dumps(BASE), encoding="utf-8")
    guard.init([footage])
    yield footage, proj
    guard.reset()


def build(env, n=12):
    footage, proj = env
    project, names, lum, exp = make_project(footage, n=n)
    return project, build_frames(proj, project, names, lum, exp, runner=Runner())


def test_preview_size_quality_and_outputs(env):
    _, proj = env
    project, frames = build(env)
    runner = JpegRunner()
    render_preview(proj, project, frames, runner=runner)
    calls = runner.render_calls()
    assert len(calls) == 12
    for args, kwargs in calls:
        assert args[args.index("--size") + 1] == "960"
        assert args[args.index("--quality") + 1] == "90"
        out = Path(args[args.index("-o") + 1])
        assert out.is_absolute()
        assert out.parent == proj / "preview"
        assert out.suffix == ".jpg" and ".part" not in out.name
        assert out in kwargs["outputs"]  # the guard checks the file LightCraft writes
    assert all("--library" in args for args in runner.all_calls)  # every call names a library
    assert len(list((proj / "preview").glob("*.jpg"))) == 12
    assert list((proj / "preview").glob("*.part.jpg")) == []


def test_preview_resume_and_render_untouched(env):
    footage, proj = env
    project, names, lum, exp = make_project(footage)
    frames = build_frames(proj, project, names, lum, exp, runner=Runner())
    render_preview(proj, project, frames, runner=JpegRunner())
    again = JpegRunner()
    render_preview(proj, project, frames, runner=again)
    assert again.calls == []
    assert not (proj / "render").exists()

    project.keyframes[names[11]] = make_params(3.0)
    frames2 = build_frames(proj, project, names, lum, exp, runner=Runner())
    changed = {a.file for a, b in zip(frames, frames2, strict=True) if a.params != b.params}
    assert 0 < len(changed) < 12
    third = JpegRunner()
    render_preview(proj, project, frames2, runner=third)
    assert {Path(c[0][2]).name for c in third.calls} == changed
    assert not (proj / "render").exists()


def test_preview_cancel_and_continue(env):
    _, proj = env
    project, frames = build(env)
    flag = threading.Event()
    count = [0]
    lock = threading.Lock()

    def hook(args, cancelled):
        with lock:
            count[0] += 1
            nth = count[0]
        if nth == 6:
            flag.set()
            raise guard.RunCancelled("cancelled")

    with pytest.raises(guard.RunCancelled):
        render_preview(proj, project, frames, cancelled=flag.is_set, runner=JpegRunner(hook=hook))
    done = list((proj / "preview").glob("*.jpg"))
    assert 0 < len(done) < 12
    assert list((proj / "preview").glob("*.part.jpg")) == []
    rest = JpegRunner()
    render_preview(proj, project, frames, runner=rest)
    assert len(rest.render_calls()) == 12 - len(done)
    assert len(list((proj / "preview").glob("*.jpg"))) == 12


def test_relative_project_folder(env, monkeypatch):
    _, proj = env
    project, frames = build(env, n=3)
    monkeypatch.chdir(proj.parent)
    runner = JpegRunner()
    render_preview(Path("proj"), project, frames, runner=runner)
    assert len(runner.calls) == 3
    for args, kwargs in runner.calls:
        assert Path(args[args.index("-o") + 1]).is_absolute()
        assert Path(args[args.index("--settings") + 1]).is_absolute()
        assert kwargs["cwd"].is_absolute()
    assert len(list((proj / "preview").glob("*.jpg"))) == 3


@pytest.mark.parametrize("value", [64, 128, 200])
def test_mean_log_brightness_known_gray(value):
    assert mean_log_brightness(gray(value)) == pytest.approx(math.log2(linear(value)), abs=1e-4)


def test_black_and_white_are_nan():
    assert math.isnan(mean_log_brightness(gray(0)))
    assert math.isnan(mean_log_brightness(gray(255)))


def test_brightness_curve_values():
    grays = [50, 90, 130, 170, 210]
    curve = brightness_curve([gray(v) for v in grays])
    assert curve.dtype == np.float64
    assert len(curve) == 5
    assert np.all(np.diff(curve) > 0)
    same = brightness_curve([gray(100), gray(100)])
    assert same[0] == same[1]
    assert math.isnan(brightness_curve([gray(100), None])[1])


def test_brightness_curve_consumes_one_at_a_time():
    alive = [0]
    peak = [0]

    def frames():
        for v in range(60, 160, 10):
            alive[0] += 1
            peak[0] = max(peak[0], alive[0])
            yield gray(v)
            alive[0] -= 1

    assert len(brightness_curve(frames())) == 10
    assert peak[0] == 1


def test_preview_curve_length_and_missing(env):
    _, proj = env
    project, frames = build(env)
    render_preview(proj, project, frames, runner=JpegRunner())
    curve = preview_curve(proj, frames)
    assert len(curve) == 12
    expected = [math.log2(linear(60 + i * 10)) for i in range(12)]
    assert curve == pytest.approx(expected, abs=0.05)
    (proj / "preview" / f"{Path(frames[4].file).stem}.jpg").unlink()
    broken = preview_curve(proj, frames)
    assert np.flatnonzero(np.isnan(broken)).tolist() == [4]
    assert np.isfinite(broken).sum() == 11
    with pytest.raises(FileNotFoundError, match=Path(frames[4].file).name):
        load_previews(proj, frames)
    assert preview_curve(proj, frames[:4]).shape == (4,)


def _blue_deviation(images, first, last):
    """Largest blue-channel deviation from the neighbours' mean (log2), bottom third."""
    third = [im[-(im.shape[0] // 3) :, :, 2].mean() for im in images[first - 1 : last + 2]]
    log = np.log2(np.array(third) + 1)
    return float(np.abs(log[1:-1] - (log[:-2] + log[2:]) / 2).max())


@pytest.mark.footage
@pytest.mark.lightcraft
def test_vis_ac6_skytree_sunrise_deflicker(tmp_path, fixtures_dir):
    """VIS-AC6: the 960 px previews of the whole skytree range, fitted and rechecked."""
    root = fixtures_dir / "footage" / "skytree_sunrise"
    footage = Path(os.environ["LAPSE_FOOTAGE_SKYTREE_SUNRISE"])
    with open(root / "frames.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    names = [r["file"] for r in rows]
    lum = [float(r["lum_ev"]) for r in rows]
    defaults = json.loads(
        (fixtures_dir / "lightcraft" / "camera_defaults_skytree_sunrise.json").read_text(
            encoding="utf-8"
        )
    )["result"]
    proj = tmp_path / "proj"
    for folder in ("settings", "cache"):
        (proj / folder).mkdir(parents=True)
    (proj / "base.json").write_text(json.dumps(defaults), encoding="utf-8")
    last = 297
    assert len(names) > last
    project = Project(
        footage=footage,
        clip_range=(0, last),
        keyframes={names[0]: defaults, names[last]: defaults},
    )
    frames = build_frames(proj, project, names, lum, [0.0] * len(names))
    render_preview(proj, project, frames)
    curve = preview_curve(proj, frames)
    images = load_previews(proj, frames)
    luts = fit_luts(images)
    before, after_scores = recheck(images, luts)
    b, a = before.score, after_scores.score
    ib, ia = int(np.nanargmax(b)), int(np.nanargmax(a))
    still = [int(i) for i in np.flatnonzero(a > THRESHOLD)]
    corrected = [apply_lut(im, lut) for im, lut in zip(images, luts, strict=True)]
    blue_before = _blue_deviation(images, 228, 238)
    blue_after = _blue_deviation(corrected, 228, 238)
    report = "\n".join(
        [
            f"frames: {len(images)}  preview_curve length: {len(curve)}",
            f"after, frames 292-295: {[round(float(a[i]), 5) for i in range(292, 296)]}",
            f"max before: {b[ib]:.5f} at frame {ib}",
            f"max after: {a[ia]:.5f} at frame {ia}",
            f"frames still above {THRESHOLD} after: {still}",
            f"blue deviation, frames 228-238, bottom third: before {blue_before:.5f} "
            f"after {blue_after:.5f}",
            f"before, frames 233 and 292-295: "
            f"{[round(float(b[i]), 5) for i in (233, 292, 293, 294, 295)]}",
        ]
    )
    print("\n" + report)
    assert len(images) == 298 and len(curve) == 298, report
    assert all(a[i] < THRESHOLD for i in range(292, 296)), report
    assert vis_ac6_problems(float(b[ib]), float(a[ia]), still, THRESHOLD) == [], report
    assert blue_after <= blue_before + 0.01, report


# The windowed passes of the headless run: same values as the whole-range functions.

WINDOWED = 40
RADIUS = 3


def _windowed_frames(n=WINDOWED):
    return [FrameResult(i, f"IMG {i:03d}.ARW", 0.0, 0.0, {}, False) for i in range(n)]


@pytest.fixture
def windowed(tmp_path):
    guard.init([tmp_path / "footage"])
    proj = tmp_path / "proj"
    (proj / "preview").mkdir(parents=True)
    rng = np.random.default_rng(3)
    x = np.linspace(0, 80, 320)[None, :, None]
    for i in range(WINDOWED):
        level = 100 + (25 if i == 17 else 0) + i % 3
        noise = rng.integers(0, 6, (240, 320, 3))
        pixels = np.clip(level + x + noise, 0, 255).astype(np.uint8)
        Image.fromarray(pixels, "RGB").save(proj / "preview" / f"IMG {i:03d}.jpg", quality=95)
    yield proj, _windowed_frames()
    guard.reset()


def test_score_previews_equals_band_scores(windowed):
    proj, frames = windowed
    expected = band_scores(load_previews(proj, frames)).score
    assert np.array_equal(score_previews(proj, frames), expected)


def test_fit_and_recheck_equals_fit_luts_and_recheck(windowed):
    proj, frames = windowed
    images = load_previews(proj, frames)
    luts = fit_luts(images)
    _, after = recheck(images, luts)
    got = fit_and_recheck(proj, frames, proj / "deflicker")
    assert np.array_equal(got, after.score)
    for frame, lut in zip(frames, luts, strict=True):
        assert np.array_equal(load_lut(proj / "deflicker", frame.position), lut.astype(np.float32))


def test_fit_and_recheck_with_a_short_radius_and_strength(windowed):
    """VIS-R3, VIS-R8: the radius is the one of the fit; the scores always use 15 frames."""
    proj, frames = windowed
    for i, frame in enumerate(frames):  # a steady ramp, which scores higher in a wider window
        gray = np.full((240, 320, 3), 60 + 3 * i, np.uint8)
        Image.fromarray(gray).save(proj / "preview" / f"{Path(frame.file).stem}.jpg", quality=95)
    images = load_previews(proj, frames)
    luts = fit_luts(images, RADIUS, 80)
    after = band_scores([apply_lut(f, lut) for f, lut in zip(images, luts, strict=True)])
    got = fit_and_recheck(proj, frames, proj / "deflicker", RADIUS, 80)
    assert np.array_equal(got, after.score)


def _peak(work):
    tracemalloc.start()
    try:
        work()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_windowed_pass_does_not_hold_the_whole_set(windowed):
    """Not half: these previews are as small as their lumas, which are all kept, and
    at the ends of the range 23 of them are read."""
    proj, frames = windowed

    def whole():
        images = load_previews(proj, frames)
        recheck(images, fit_luts(images, RADIUS))

    whole_peak = _peak(whole)
    windowed_peak = _peak(lambda: fit_and_recheck(proj, frames, proj / "deflicker", RADIUS))
    print(windowed_peak, whole_peak)
    assert windowed_peak < whole_peak * 3 / 4


def test_fit_and_recheck_rejects_no_frames(windowed):
    proj, _ = windowed
    with pytest.raises(ValueError):
        fit_and_recheck(proj, [], proj / "deflicker")


def test_preview_curve_region_takes_the_rectangle(env):
    _, proj = env
    project, frames = build(env, n=2)
    (proj / "preview").mkdir(exist_ok=True)
    image = np.full((64, 96, 3), 40, np.uint8)
    image[:32] = 200
    for frame in frames:
        Image.fromarray(image, "RGB").save(proj / "preview" / f"{Path(frame.file).stem}.jpg", "PNG")
    top = preview_curve(proj, frames, (0.0, 0.0, 1.0, 0.5))
    assert top == pytest.approx([math.log2(linear(200))] * 2, abs=1e-4)
    assert np.array_equal(preview_curve(proj, frames), preview_curve(proj, frames, None))


def test_a_picture_that_lies_the_other_way_round_is_named(windowed):
    """VIS-AC16: a wrong orientation mark would put a turned picture into the film."""
    proj, frames = windowed
    file = proj / "preview" / "IMG 004.jpg"
    with Image.open(file) as image:
        image.transpose(Image.Transpose.ROTATE_90).save(file, quality=95)
    with pytest.raises(ValueError, match=r"IMG 004\.ARW 的横竖方向"):
        score_previews(proj, frames)
