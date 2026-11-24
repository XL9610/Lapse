"""As-shot white balance inversion: LC-AC12, LC-AC5 (spec 12 LC-R6)."""

import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lapse import guard
from lapse.lightcraft import (
    Grading,
    LightCraftNotConfigured,
    LightCraftRenderError,
    RenderRequest,
    WhiteBalance,
    make_render,
    read_back,
    resolve_white_balance,
)

CLI = "/opt/lightcraft/lightcraft-cli"
ASSHOT = (5200.0, 12.0)  # the stand-in's true as-shot colour


@pytest.fixture(autouse=True)
def _guard(tmp_path):
    guard.init([tmp_path / "footage"])
    yield
    guard.reset()


def standin(truth, calls=None):
    """A render whose channel ratios are smooth, monotone functions of (temp, tint)."""

    def render(request):
        if calls is not None:
            calls.append(request)
        temp = truth[0] if request.temp is None else request.temp
        tint = truth[1] if request.tint is None else request.tint
        blue_red = -1.3 * np.log2(temp / 6500) + 0.004 * tint
        balance = -0.02 * tint + 0.05 * np.log2(temp / 6500)
        r = 0.3
        b = r * 2**blue_red
        g = np.sqrt(r * b * 2**balance)
        linear = np.array([[[r, g, b]]])
        return linear ** (1 / 2.2) * 255

    return render


def grading(mode, temp=6500.0, tint=0.0):
    wb = WhiteBalance(mode, temp, tint)
    return Grading(1, "a.jpg", 0.0, 0.0, wb, {"wb": {"mode": mode, "temp": temp, "tint": tint}})


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "footage" / "a.jpg"
    path.parent.mkdir()
    path.write_bytes(b"x" * 10)
    return path


@pytest.mark.parametrize(
    "truth", [(2800, -80), (4000, -30), (5200, 12), (6500, 0), (9000, 60), (15000, 95)]
)
def test_solves_temp_and_tint(photo, tmp_path, truth):
    wb = resolve_white_balance(photo, grading("asShot"), standin(truth), tmp_path / "work")
    assert wb.mode == "custom"
    assert wb.temp == pytest.approx(truth[0], rel=0.01)
    assert abs(wb.tint - truth[1]) <= 2


def test_cache_and_changed_file(photo, tmp_path):
    work = tmp_path / "work"
    calls = []
    render = standin(ASSHOT, calls)
    first = resolve_white_balance(photo, grading("asShot"), render, work)
    assert len(calls) > 1
    calls.clear()
    assert resolve_white_balance(photo, grading("asShot"), render, work) == first
    assert calls == []
    photo.write_bytes(b"y" * 11)
    resolve_white_balance(photo, grading("asShot"), render, work)
    assert calls
    calls.clear()
    stat = photo.stat()
    os.utime(photo, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    resolve_white_balance(photo, grading("asShot"), render, work)
    assert calls


@pytest.mark.parametrize("mode", ["custom", "auto", "daylight"])
def test_other_modes_do_not_render(photo, tmp_path, mode):
    calls = []
    work = tmp_path / "work"
    wb = resolve_white_balance(photo, grading(mode, 4321.0, -7.0), standin(ASSHOT, calls), work)
    assert (wb.temp, wb.tint) == (4321.0, -7.0)
    assert calls == []
    assert not work.exists()


def test_corrupt_cache_is_ignored(photo, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    for text in ("{not json", "[1, 2]", json.dumps({"a.jpg": {"temp": "x"}})):
        (work / "wb_cache.json").write_text(text)
        wb = resolve_white_balance(photo, grading("asShot"), standin(ASSHOT), work)
        assert wb.temp == pytest.approx(ASSHOT[0], rel=0.01)


class Runner:
    def __init__(self, returncode=0):
        self.calls = []
        self.returncode = returncode

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        out = args[args.index("-o") + 1]
        Image.new("RGB", (4, 4), (200, 100, 50)).save(out, "JPEG")
        return subprocess.CompletedProcess(args, self.returncode, b"", b"")


def test_real_render_command(photo, tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    work = tmp_path / "work"
    runner = Runner()
    render = make_render(grading("asShot"), work, runner=runner)
    image = render(RenderRequest(photo, 5000.0, 10.0))
    assert image.shape == (4, 4, 3)
    args, kwargs = runner.calls[0]
    assert isinstance(args, list)
    assert args[:3] == [Path(CLI), "render", photo]
    out = args[args.index("-o") + 1]
    assert args[args.index("--size") + 1] == "480"
    assert "--settings" in args
    assert "wb.temp=5000.0" in args and "wb.tint=10.0" in args
    assert out in kwargs["outputs"]
    assert not out.exists()  # the probe is deleted through the guard
    assert json.loads((work / "_wb_settings.json").read_text())["wb"]["mode"] == "asShot"
    runner.calls.clear()
    render(RenderRequest(photo))
    assert not any(a.startswith("wb.") for a in runner.calls[0][0] if isinstance(a, str))


def test_real_render_refuses_footage_folder(photo, monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    with pytest.raises(guard.FootageWriteError):
        make_render(grading("asShot"), photo.parent, runner=Runner())


def test_real_render_with_runner_that_would_write_footage(photo, tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    make_render(grading("asShot"), tmp_path / "work", runner=guard.run)
    # guard.run itself refuses an output inside a footage folder
    with pytest.raises(guard.FootageWriteError):
        guard.run([CLI, "render"], outputs=[photo.parent / "o.jpg"], cwd=tmp_path)


def test_not_configured_calls_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    runner = Runner()
    with pytest.raises(LightCraftNotConfigured):
        make_render(grading("asShot"), tmp_path / "work", runner=runner)
    assert runner.calls == []
    assert not (tmp_path / "work").exists()


@pytest.mark.lightcraft
@pytest.mark.footage
def test_dsc00180_as_shot(tmp_path):
    """LC-AC5. Needs LightCraft and the Fuji sunset footage (Windows)."""
    from lapse.lightcraft import lightcraft_config

    footage = Path(os.environ["LAPSE_FOOTAGE_FUJI_SUNSET"])
    source = next(footage.rglob("DSC00180.*"))
    guard.reset()
    guard.init([footage])
    config = lightcraft_config()
    library = tmp_path / "library"
    guard.make_dir(library, parents=True, exist_ok=True)
    # import the photo into a temporary library; `develop.get` is read through read_back
    result = guard.run(
        [config.cli, "run", "--library", library, "--import", source, "develop.get"],
        outputs=[library],
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    back = read_back(library, [source.name], tmp_path)
    assert back.state == "ok"
    grading_ = back.gradings[source.name]
    assert grading_.wb.mode == "asShot"
    work = tmp_path / "work"
    wb = resolve_white_balance(source, grading_, make_render(grading_, work), work)
    assert wb.temp == pytest.approx(6533, abs=100)


def test_failed_render_removes_probe(photo, tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    runner = Runner(returncode=1)
    render = make_render(grading("asShot"), tmp_path / "work", runner=runner)
    with pytest.raises(LightCraftRenderError):
        render(RenderRequest(photo))
    assert not (tmp_path / "work" / "_wb_probe.jpg").exists()
