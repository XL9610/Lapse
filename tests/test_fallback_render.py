"""EXP-R8 / EXP-AC10: the fallback render, with a stand-in decoder and synthetic frames (no
rawpy decode of a real file, no LightCraft, no ffmpeg)."""

import errno
import math
import threading
from collections import namedtuple
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from lapse import fallback_render, guard, headless
from lapse.core.level import level
from lapse.core.look import render_frame
from lapse.core.meter import decode_linear, resize_to_long_edge
from lapse.core.project import LevelSettings, Project
from lapse.core.transition_frames import FrameResult
from lapse.core.workflow import Status
from lapse.export import InsufficientSpaceError, estimate_render_bytes
from lapse.fallback_render import (
    FALLBACK_MAX_PARALLEL,
    FallbackDecoder,
    FallbackRenderError,
    fallback_frames,
    render_fallback_export_frames,
)
from lapse.headless import BadArgs, export_sequence
from lapse.render import render_export_frames
from tests.test_render import Runner, make_params

WB0 = (2.0, 1.0, 1.5, 1.0)
Usage = namedtuple("Usage", "total used free")


class Stand:
    """The stand-in `FallbackDecoder`: records every call, optionally holds or varies frames."""

    def __init__(self, shape=(18, 32), value=0.25, wbs=None):
        self.shape, self.value = shape, value
        self.wbs = wbs or {}
        self.calls, self.wb_calls, self.order = [], [], []
        self.lock = threading.Lock()
        self.running = self.peak = 0
        self.gate = None
        self.on_decode = None
        self.exact = False
        self.as_shot = False

    def camera_wb(self, path):
        with self.lock:
            self.wb_calls.append(Path(path).name)
            self.order.append("wb")
        return self.wbs.get(Path(path).name, WB0)

    def image(self, long_edge):
        h, w = self.shape
        if self.exact:
            h, w = (long_edge, long_edge * 9 // 16) if h > w else (long_edge * 9 // 16, long_edge)
        ramp = np.linspace(0.8, 1.2, w, dtype=np.float32)[None, :, None]
        return np.clip(np.full((h, w, 3), self.value, np.float32) * ramp, 0, 1)

    def decode(self, path, long_edge):
        with self.lock:
            self.calls.append((Path(path).name, long_edge))
            self.order.append("decode")
            self.running += 1
            self.peak = max(self.peak, self.running)
            if self.gate is not None and self.running >= FALLBACK_MAX_PARALLEL:
                self.gate.set()
        try:
            if self.gate is not None:
                assert self.gate.wait(10)
            if self.on_decode:
                self.on_decode(Path(path).name)
            image = self.image(long_edge)
            if self.as_shot:  # a decode that applied this file's own camera white balance
                wb = np.asarray(self.wbs.get(Path(path).name, WB0)[:3], np.float32)
                image = np.clip(image * (wb / wb[1]), 0, 1)
            return image
        finally:
            with self.lock:
                self.running -= 1

    @property
    def decoder(self):
        return FallbackDecoder(self.camera_wb, self.decode)


@pytest.fixture
def env(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    guard.init([footage])
    (tmp_path / "proj").mkdir()
    yield footage, tmp_path / "proj"
    guard.reset()


def make(footage, n=6, corr=0.0, **kwargs):
    names = [f"IMG{i:03d}.ARW" for i in range(n)]
    for name in names:
        (footage / name).write_bytes(b"raw " + name.encode())
    project = Project(footage=footage, clip_range=(0, n - 1), **kwargs)
    frames = [FrameResult(i, name, 0.0, corr, {}, False) for i, name in enumerate(names)]
    return project, frames


def read(proj, frame):
    with Image.open(proj / "render" / f"{Path(frame.file).stem}.jpg") as image:
        return np.asarray(image.convert("RGB"), np.float64)


def ev_of(rgb):
    lin = np.where(rgb / 255 <= 0.04045, rgb / 255 / 12.92, ((rgb / 255 + 0.055) / 1.055) ** 2.4)
    return math.log2(float((lin @ np.array([0.2126, 0.7152, 0.0722])).mean()))


# EXP-AC10 black border -------------------------------------------------------------------


class FakeRaw:
    """A `rawpy` stand-in: a 40 x 30 sensor with a black frame around the active area."""

    camera_whitebalance = (2.0, 1.0, 1.5, 1.0)

    def __init__(self, flip):
        self.sizes = SimpleNamespace(
            crop_left_margin=4,
            crop_top_margin=2,
            crop_width=32,
            crop_height=24,
            width=40,
            height=30,
            flip=flip,
        )

    def postprocess(self, params):
        mask = np.zeros((30, 40))
        mask[2:26, 4:36] = 1
        mask = {0: mask, 3: np.rot90(mask, 2), 5: np.rot90(mask, 1), 6: np.rot90(mask, -1)}[
            self.sizes.flip
        ]
        if params.half_size:
            mask = mask[::2, ::2]
        return np.repeat((mask * 65535).astype(np.uint16)[..., None], 3, axis=2)


@pytest.mark.parametrize("flip", [0, 3, 5, 6])
@pytest.mark.parametrize("half", [True, False])
def test_border_is_cropped_in_every_orientation(flip, half):
    out = decode_linear(FakeRaw(flip), half_size=half)
    factor = 2 if half else 1
    expected = (24, 32) if flip in (0, 3) else (32, 24)
    assert out.shape == (expected[0] // factor, expected[1] // factor, 3)
    assert out.min() == 1.0


def test_border_the_decoders_crop_is_written_as_is(env):
    footage, proj = env
    project, frames = make(footage, n=2)
    stand = Stand()
    original = stand.image
    stand.image = lambda edge: np.pad(original(edge), ((2, 2), (3, 3), (0, 0)))[2:-2, 3:-3]
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert read(proj, frames[0]).shape == (18, 32, 3)


def test_resize_to_long_edge_scales_both_ways():
    small = np.full((9, 16, 3), 0.5, np.float32)
    assert resize_to_long_edge(small, 64).shape == (36, 64, 3)
    assert resize_to_long_edge(small.transpose(1, 0, 2), 64).shape == (64, 36, 3)
    assert resize_to_long_edge(np.full((36, 64, 3), 0.5, np.float32), 16).shape == (9, 16, 3)


# EXP-AC10 locked white balance -----------------------------------------------------------


def test_the_first_frames_white_balance_is_locked(env):
    footage, proj = env
    project, frames = make(footage, n=2)
    wb1 = (2.4, 1.0, 1.2, 1.0)
    stand = Stand(value=0.1, wbs={"IMG001.ARW": wb1})
    stand.as_shot = True
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    lin = stand.image(1920)
    for frame, frame_wb in zip(frames, (WB0, wb1), strict=True):
        shot = np.clip(lin * (np.asarray(frame_wb[:3], np.float32) / frame_wb[1]), 0, 1)
        want = render_frame(shot, WB0, frame_wb, 0.0)
        assert np.abs(read(proj, frame) - want).mean() <= 2
    first, second = (read(proj, f).mean(axis=(0, 1)) for f in frames)
    assert np.allclose(first / first[1], second / second[1], rtol=0.02)


def test_the_first_white_balance_is_read_once_before_any_decode_even_when_current(env):
    footage, proj = env
    project, frames = make(footage, n=3)
    render_fallback_export_frames(proj, project, frames, decoder=Stand().decoder)
    stand = Stand()
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert stand.wb_calls == ["IMG000.ARW"] and stand.calls == []
    stand = Stand()
    (proj / "render" / "IMG002.stamp").unlink()
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert stand.wb_calls.count("IMG000.ARW") == 1
    assert stand.order[0] == "wb" and stand.order.index("decode") > 0


# EXP-AC10 no grading ---------------------------------------------------------------------


class Poison(dict):
    def __getitem__(self, key):
        raise AssertionError("keyframes were read")

    get = items = values = keys = __iter__ = __len__ = __getitem__


def test_no_keyframe_no_base_no_lightcraft(env, monkeypatch):
    footage, proj = env
    plain, frames = make(footage, n=3)
    render_fallback_export_frames(proj, plain, frames, decoder=Stand().decoder)
    want = [read(proj, f) for f in frames]
    poisoned = replace(plain, keyframes=Poison(), clip_range=(0, 2))
    boom = AssertionError("LightCraft was used")

    def refuse(*args, **kwargs):
        raise boom

    for name in ("lightcraft_config", "build_frames"):
        for module in ("lapse.render", "lapse.headless"):
            if hasattr(__import__(module, fromlist=["x"]), name):
                monkeypatch.setattr(f"{module}.{name}", refuse)
    other = proj.parent / "proj2"
    other.mkdir()
    names = [f.file for f in frames]
    frames2 = fallback_frames(poisoned, names, [0.0] * 3, [0.0] * 3)
    render_fallback_export_frames(other, poisoned, frames2, decoder=Stand().decoder)
    for frame, expected in zip(frames, want, strict=True):
        assert np.array_equal(read(other, frame), expected)
    assert not (other / "base.json").exists() and not (other / "settings").exists()


def test_fallback_frames_follow_level_of_the_clip_range(env):
    footage, _ = env
    names = [f"IMG{i:03d}.ARW" for i in range(10)]
    lum = [0.0, 0.0, 0.1, 0.0, 0.3, 0.1, 0.0, 0.2, 0.0, 0.0]
    exposure = [0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0]
    project = Project(footage=footage, clip_range=(2, 8))
    frames = fallback_frames(project, names, lum, exposure)
    want = level(np.array(lum)[2:9], np.array(exposure)[2:9]).corr
    assert [f.position for f in frames] == list(range(2, 9))
    assert [f.file for f in frames] == names[2:9]
    assert np.allclose([f.corr for f in frames], want)
    assert all(f.params == {} and not f.is_keyframe for f in frames)


# EXP-AC10 level --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("enabled", "strength", "applied"),
    [(True, 100.0, 1.0), (True, 50.0, 0.5), (False, 100.0, 0.0)],
)
def test_level_correction_is_corr_times_strength(env, enabled, strength, applied):
    footage, proj = env
    project, frames = make(footage, n=1, corr=1.0)
    project.level = LevelSettings(enabled=enabled, strength=strength)
    render_fallback_export_frames(proj, project, frames, decoder=Stand().decoder)
    want = render_frame(Stand().image(1920), WB0, WB0, applied)
    assert np.abs(read(proj, frames[0]) - want).mean() <= 2
    assert (proj / "render" / "IMG000.stamp").read_text().count(f"corr={applied!r}") == 1


def test_a_constant_sequence_has_no_brightness_step(env):
    footage, proj = env
    names = [f"IMG{i:03d}.ARW" for i in range(20)]
    project, frames = make(footage, n=20)
    frames = fallback_frames(project, names, [0.0] * 20, [0.0] * 20)
    assert all(f.corr == 0.0 for f in frames)
    render_fallback_export_frames(proj, project, frames, decoder=Stand().decoder)
    evs = [ev_of(read(proj, f)) for f in frames]
    assert max(abs(b - a) for a, b in zip(evs, evs[1:], strict=False)) <= 0.02


# Format, resume, engines ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "portrait"), [((1920, 1080), False), ((1920, 1080), True), ((3840, 2160), False)]
)
def test_format_and_size(env, size, portrait):
    footage, proj = env
    project, frames = make(footage, n=1)
    project.export = replace(project.export, size=size)
    stand = Stand(shape=(18, 8) if portrait else (18, 32))
    stand.exact = True
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert stand.calls == [("IMG000.ARW", size[0])]
    path = proj / "render" / "IMG000.jpg"
    with Image.open(path) as image:
        assert image.format == "JPEG"
        assert max(image.size) == size[0]
        assert (image.size[1] == size[0]) is portrait
        check = Image.fromarray(np.asarray(image), "RGB")
        quant = {k: list(v) for k, v in image.quantization.items()}
    from io import BytesIO

    buffer = BytesIO()
    check.save(buffer, format="JPEG", quality=95)
    with Image.open(BytesIO(buffer.getvalue())) as ref:
        assert quant == {k: list(v) for k, v in ref.quantization.items()}
    assert not list((proj / "render").glob("*.part.jpg"))


def test_resume_redoes_only_what_changed(env):
    footage, proj = env
    project, frames = make(footage)
    stand = Stand()
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert len(stand.calls) == 6
    again = Stand()
    render_fallback_export_frames(proj, project, frames, decoder=again.decoder)
    assert again.calls == []
    one = Stand()
    changed = [*frames[:2], replace(frames[2], corr=0.5), *frames[3:]]
    render_fallback_export_frames(proj, project, changed, decoder=one.decoder)
    assert [c[0] for c in one.calls] == ["IMG002.ARW"]
    strength = Stand()
    project.level = LevelSettings(enabled=True, strength=50.0)
    render_fallback_export_frames(proj, project, changed, decoder=strength.decoder)
    assert [c[0] for c in strength.calls] == ["IMG002.ARW"]  # only the frame with a non-zero corr
    path = footage / "IMG004.ARW"
    path.write_bytes(b"different size of file")
    src = Stand()
    render_fallback_export_frames(proj, project, changed, decoder=src.decoder)
    assert [c[0] for c in src.calls] == ["IMG004.ARW"]
    wb = Stand(wbs={"IMG000.ARW": (2.2, 1.0, 1.4, 1.0)})
    render_fallback_export_frames(proj, project, changed, decoder=wb.decoder)
    assert len(wb.calls) == 6
    project.export = replace(project.export, size=(3840, 2160))
    size = Stand(wbs={"IMG000.ARW": (2.2, 1.0, 1.4, 1.0)})
    render_fallback_export_frames(proj, project, changed, decoder=size.decoder)
    assert len(size.calls) == 6


def test_a_frame_that_is_not_whole_is_rendered_again(env):
    footage, proj = env
    project, frames = make(footage, n=3)
    render_fallback_export_frames(proj, project, frames, decoder=Stand().decoder)
    whole = proj / "render" / "IMG001.jpg"
    whole.write_bytes(whole.read_bytes()[:-100])
    stand = Stand()
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert [c[0] for c in stand.calls] == ["IMG001.ARW"]


def test_engine_switch_rerenders_every_frame(env, monkeypatch):
    footage, proj = env
    project, frames = make(footage, n=4)
    lc_frames = [replace(f, params=make_params(0.0)) for f in frames]
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(proj / "cli"))
    first = Runner()
    render_export_frames(proj, project, lc_frames, runner=first)
    lightcraft_stamp = (proj / "render" / "IMG000.stamp").read_text()
    stand = Stand()
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert len(stand.calls) == 4
    fallback_stamp = (proj / "render" / "IMG000.stamp").read_text()
    again = Runner()
    render_export_frames(proj, project, lc_frames, runner=again)
    assert len(again.render_calls()) == 4
    assert lightcraft_stamp.startswith("size=1920 quality=95 settings=")
    assert fallback_stamp.startswith("engine=fallback size=1920 quality=95 corr=")


# Space, progress, cancel --------------------------------------------------------------


def test_space_is_checked_before_anything(env):
    footage, proj = env
    project, frames = make(footage)
    stand = Stand()
    need = estimate_render_bytes(6, project.export.size)
    with pytest.raises(InsufficientSpaceError):
        render_fallback_export_frames(
            proj, project, frames, decoder=stand.decoder, disk_usage=lambda p: Usage(1, 1, 10)
        )
    assert not (proj / "render").exists() and stand.calls == []
    with pytest.raises(InsufficientSpaceError):
        render_fallback_export_frames(
            proj,
            project,
            frames,
            decoder=stand.decoder,
            disk_usage=lambda p: Usage(1, 1, need),
            extra_bytes=1,
        )
    assert not (proj / "render").exists() and stand.calls == []


def test_a_full_disk_while_writing_names_the_drive(env, monkeypatch):
    footage, proj = env
    project, frames = make(footage, n=3)
    real = fallback_render.save_image

    def save(image, target, **kwargs):
        real(image, target, **kwargs)
        if "IMG001" in str(target):
            raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(fallback_render, "save_image", save)
    free = iter([10**12])  # the first check has room; later (after the failed write) none

    def usage(path):
        return Usage(1, 1, next(free, 0))

    with pytest.raises(InsufficientSpaceError, match="空间写满了"):
        render_fallback_export_frames(
            proj,
            project,
            frames,
            decoder=Stand().decoder,
            disk_usage=usage,
        )
    assert not list((proj / "render").glob("*.part.jpg"))


def test_a_decode_error_names_the_file(env):
    footage, proj = env
    project, frames = make(footage, n=3)
    stand = Stand()

    def fail(name):
        if name == "IMG001.ARW":
            raise ValueError("bad raw")

    stand.on_decode = fail
    with pytest.raises(FallbackRenderError, match="IMG001.ARW"):
        render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert not list((proj / "render").glob("*.part.jpg"))


def test_progress_counts_only_frames_rendered_now(env):
    footage, proj = env
    project, frames = make(footage, n=5)
    seen = []
    render_fallback_export_frames(
        proj,
        project,
        frames[:2],
        decoder=Stand().decoder,
        progress=lambda d, t: seen.append((d, t)),
    )
    assert seen == [(0, 2), (1, 2), (2, 2)]
    seen.clear()
    render_fallback_export_frames(
        proj, project, frames, decoder=Stand().decoder, progress=lambda d, t: seen.append((d, t))
    )
    assert seen == [(0, 3), (1, 3), (2, 3), (3, 3)]


def test_cancel_leaves_no_part_file_and_stops_starting(env):
    footage, proj = env
    project, frames = make(footage, n=8)
    stand = Stand()
    flag = threading.Event()
    stand.on_decode = lambda name: flag.set()
    with pytest.raises(guard.RunCancelled):
        render_fallback_export_frames(
            proj, project, frames, decoder=stand.decoder, cancelled=flag.is_set
        )
    assert len(stand.calls) <= FALLBACK_MAX_PARALLEL
    assert not list((proj / "render").glob("*.part.jpg"))
    assert not list((proj / "render").glob("*.jpg"))


def test_parallelism_stays_within_the_limit(env):
    footage, proj = env
    project, frames = make(footage, n=8)
    stand = Stand()
    stand.gate = threading.Event()
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert stand.peak == FALLBACK_MAX_PARALLEL
    assert len(stand.calls) == 8


# One path through export_sequence and run_headless --------------------------------------


def failing_runner(*args, **kwargs):
    raise AssertionError("LightCraft was called")


def test_export_sequence_with_the_fallback_engine(env, monkeypatch):
    footage, proj = env
    project, frames = make(footage, n=4)
    project.workflow.complete(1)
    encoded = []
    monkeypatch.setattr(headless, "encode_mp4", lambda files, *a, **k: encoded.extend(files))
    monkeypatch.setattr(
        "lapse.lightcraft.lightcraft_config", lambda: (_ for _ in ()).throw(AssertionError("lc"))
    )
    phases = []
    files = export_sequence(
        proj,
        project,
        frames,
        footage.parent / "out.mp4",
        {"engine": "fallback"},
        deflicker=False,
        runner=failing_runner,
        progress=lambda phase, done, total: phases.append(phase),
        fallback_decoder=Stand().decoder,
    )
    assert project.export.engine == "fallback"
    assert files == encoded == [proj / "render" / f"IMG{i:03d}.jpg" for i in range(4)]
    assert [p for i, p in enumerate(phases) if i == 0 or p != phases[i - 1]] == ["render", "encode"]
    assert project.workflow.status(7) is Status.DONE
    assert not (proj / "render" / "lut").exists()


def test_export_sequence_refuses_the_deflicker_with_the_fallback(env):
    footage, proj = env
    project, frames = make(footage, n=2)
    stand = Stand()
    with pytest.raises(BadArgs):
        export_sequence(
            proj,
            project,
            frames,
            footage.parent / "out.mp4",
            {"engine": "fallback"},
            deflicker=True,
            runner=failing_runner,
            fallback_decoder=stand.decoder,
        )
    assert (
        stand.calls == []
        and not (proj / "render").exists()
        and project.export.engine == "lightcraft"
    )


def test_run_headless_from_step_7_needs_only_step_1(tmp_path, monkeypatch):
    from tests.test_run import FOLDER_FRAMES, Rig

    footage = tmp_path / "footage"
    footage.mkdir()
    for i in range(FOLDER_FRAMES):
        (footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    rig = Rig(footage)
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    monkeypatch.setattr(
        "lapse.lightcraft.lightcraft_config", lambda: (_ for _ in ()).throw(AssertionError("lc"))
    )
    guard.init([footage])
    try:
        proj = tmp_path / "proj"
        out = tmp_path / "out.mp4"
        base = headless.RunOptions(footage=footage, project=proj, output=out, to_step=1)
        headless.run_headless(base, reader=rig.reader, decoder=rig.decoder, runner=failing_runner)
        options = replace(base, from_step=7, to_step=7, engine="fallback")
        headless.check_options(options)
        headless.check_ready(options)
        with pytest.raises(headless.NotReady):
            headless.check_ready(replace(options, engine=None))
        with pytest.raises(BadArgs):
            headless.check_options(replace(options, deflicker="on"))
        encoded = []
        monkeypatch.setattr(headless, "encode_mp4", lambda files, *a, **k: encoded.extend(files))
        stand = Stand()
        result = headless.run_headless(
            options,
            reader=rig.reader,
            decoder=rig.decoder,
            runner=failing_runner,
            fallback_decoder=stand.decoder,
        )
        assert result.frame_count == 30
        assert len(stand.calls) == len(encoded) == 30
    finally:
        guard.reset()


# Imports -------------------------------------------------------------------------------


def test_the_module_imports_no_qt_and_no_subprocess():
    import subprocess
    import sys

    code = (
        "import sys, lapse, lapse.fallback_render;"
        "print('PySide6' in sys.modules,"
        " 'subprocess' in vars(sys.modules['lapse.fallback_render']))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=True
    )
    assert out.stdout.split() == ["False", "False"]


# Export blocker and the review recipe ---------------------------------------------------


def test_the_export_blocker_for_the_fallback(env):
    from lapse.lightcraft import LightCraftConfig
    from lapse.ui_state import export_blocker

    footage, _ = env
    project, _ = make(footage, n=2)
    missing = LightCraftConfig(cli=None, app=None, missing=("LAPSE_LIGHTCRAFT_CLI",))
    output = {"allowed": True, "reason": None}

    def blocker():
        return export_blocker(project, output, ffmpeg=True, lightcraft=missing, running=())

    assert blocker() == missing.status  # lightcraft engine: as before
    project.export = replace(project.export, engine="fallback")
    assert blocker() is None
    project.export = replace(project.export, apply_deflicker=True)
    assert "不套用视觉去闪" in blocker()


def test_the_review_recipe_names_the_variable(monkeypatch):
    import importlib.util

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("lapse_review_tool", root / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    monkeypatch.delenv("LAPSE_FOOTAGE_FUJI_SUNSET", raising=False)
    monkeypatch.setattr("lapse.env.load_env_local", lambda: None)
    with pytest.raises(SystemExit, match="LAPSE_FOOTAGE_FUJI_SUNSET"):
        review.RECIPES["EXP-AC5"]()


def _review_tool():
    import importlib.util

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("lapse_review_tool", root / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    return review


def _picture():
    ramp = np.linspace(0.3, 0.7, 64, dtype=np.float64)[None, :, None]
    return np.broadcast_to(ramp, (48, 64, 3)).copy()


@pytest.mark.parametrize("side", ["top", "bottom", "left", "right"])
def test_the_border_check_reports_a_black_border_on_one_side(side):
    rgb = _picture()
    {"top": rgb[:8], "bottom": rgb[-8:], "left": rgb[:, :8], "right": rgb[:, -8:]}[side][:] = 0
    found = _review_tool().black_border_sides(rgb)
    assert [item[0] for item in found] == [side]
    assert found[0][1] < 1 and found[0][2] > 50


def test_the_border_check_passes_a_picture_that_is_dark_at_the_bottom():
    rgb = _picture()
    rgb[-24:] *= 0.15  # a dark silhouette: the dark part is wider than the strip
    assert _review_tool().black_border_sides(rgb) == []
    rgb = _picture()
    rgb[-16:] = np.linspace(0.12, 0.1, 16)[:, None, None]  # a gradient into the dark
    assert _review_tool().black_border_sides(rgb) == []
