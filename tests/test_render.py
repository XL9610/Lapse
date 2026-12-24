"""Per-frame render and transition output: LC-AC10, TR-AC9 (spec 12 LC-R7, TR-R8)."""

import copy
import csv
import json
import os
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from lapse import guard
from lapse.core.project import LevelSettings, Project
from lapse.lightcraft import (
    _DEVELOP_FIELDS,
    LightCraftFormatError,
    LightCraftNotConfigured,
    LightCraftRenderError,
)
from lapse.render import build_frames, render_frames, write_frames_csv
from tests.lc_libraries import LibraryRunner

FIXTURE = Path(__file__).parent / "fixtures" / "lightcraft" / "develop_get_custom.json"
BASE = json.loads(FIXTURE.read_text(encoding="utf-8"))["result"]
HEADER = "position,file,lum,corr,exposure,temperature,tint,is_keyframe"


def make_params(exposure, **wb):
    params = copy.deepcopy(BASE)
    params["light"]["exposure"] = exposure
    params["wb"].update(wb)
    return params


Runner = LibraryRunner  # answers the render libraries (spec 12 LC-R18 to LC-R20)


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", "/opt/lightcraft/lightcraft-cli")
    footage = tmp_path / "footage"
    footage.mkdir()
    proj = tmp_path / "proj"
    for folder in ("settings", "render", "cache"):
        (proj / folder).mkdir(parents=True)
    (proj / "base.json").write_text(json.dumps(BASE), encoding="utf-8")
    guard.init([footage])
    yield footage, proj
    guard.reset()


def make_project(footage, n=12, keyframes=None, **kwargs):
    names = [f"IMG {i:03d}.ARW" for i in range(n)]
    keyframes = {names[0]: make_params(0.0), names[n - 1]: make_params(2.0)} | (keyframes or {})
    project = Project(footage=footage, clip_range=(0, n - 1), keyframes=keyframes, **kwargs)
    lum = [float(i) / 10 for i in range(n)]
    return project, names, lum, [0.0] * n


def build(env, **kwargs):
    footage, proj = env
    project, names, lum, exp = make_project(footage, **kwargs)
    frames = build_frames(proj, project, names, lum, exp, runner=Runner())
    return project, frames


def test_settings_are_complete_develop_get(env):
    _, proj = env
    project, frames = build(env)
    render_frames(proj, project, frames, size=1080, quality=90, runner=Runner())
    files = sorted((proj / "settings").glob("*.json"))
    assert len(files) == 12
    for f in files:
        assert set(json.loads(f.read_text(encoding="utf-8"))) >= set(_DEVELOP_FIELDS)


@pytest.mark.parametrize("where", ["base", "keyframe"])
def test_missing_field_raises_before_anything(env, where):
    footage, proj = env
    project, names, lum, exp = make_project(footage)
    if where == "base":
        broken = {k: v for k, v in BASE.items() if k != "grain"}
        (proj / "base.json").write_text(json.dumps(broken), encoding="utf-8")
    else:
        del project.keyframes[names[0]]["grain"]
    runner = Runner()
    with pytest.raises(LightCraftFormatError, match="grain"):
        build_frames(proj, project, names, lum, exp, runner=runner)
    assert runner.calls == []
    assert list((proj / "settings").iterdir()) == []


def test_at_most_two_processes(env):
    """LC-AC10, carried over: the render libraries are two, one process each, never more."""
    _, proj = env
    project, frames = build(env, n=16)
    runner = Runner(delay=0.05)
    render_frames(proj, project, frames, size=1080, quality=90, runner=runner)
    assert runner.peak == 2
    assert len(runner.render_calls()) == 16
    libraries = {args[args.index("--library") + 1] for args in runner.all_calls}
    assert libraries == {proj / "cache" / "render-library-0", proj / "cache" / "render-library-1"}


def test_resume_skips_unchanged_and_rerenders_changed(env):
    footage, proj = env
    project, names, lum, exp = make_project(footage)
    frames = build_frames(proj, project, names, lum, exp, runner=Runner())
    first = Runner()
    render_frames(proj, project, frames, size=1080, quality=90, runner=first)
    assert len(first.calls) == 12
    again = Runner()
    render_frames(proj, project, frames, size=1080, quality=90, runner=again)
    assert again.calls == []

    project.keyframes[names[11]] = make_params(3.0)
    frames2 = build_frames(proj, project, names, lum, exp, runner=Runner())
    changed = {a.file for a, b in zip(frames, frames2, strict=True) if a.params != b.params}
    assert 0 < len(changed) < 12
    third = Runner()
    render_frames(proj, project, frames2, size=1080, quality=90, runner=third)
    rendered = {Path(c[0][2]).name for c in third.calls}
    assert rendered == changed


def test_size_or_quality_change_rerenders(env):
    _, proj = env
    project, frames = build(env, n=4)
    render_frames(proj, project, frames, size=1080, quality=90, runner=Runner())
    for size, quality in ((2160, 90), (2160, 80)):
        runner = Runner()
        render_frames(proj, project, frames, size=size, quality=quality, runner=runner)
        assert len(runner.calls) == 4
        again = Runner()
        render_frames(proj, project, frames, size=size, quality=quality, runner=again)
        assert again.calls == []


def rendered_again(proj, project, frames, folder="render"):
    runner = Runner()
    render_frames(proj, project, frames, size=1080, quality=90, folder=folder, runner=runner)
    return sorted(Path(c[0][2]).name for c in runner.calls)


def test_lc_ac10_settings_written_for_another_folder_do_not_make_an_image_current(env):
    """LC-AC10: `settings/` is shared; step 5 with a new grading left step 7 its old pictures."""
    _, proj = env
    project, frames = build(env, n=4)
    names = [f.file for f in frames]
    assert rendered_again(proj, project, frames, "render") == names
    regraded = [replace(f, params=make_params(4.0)) for f in frames]
    assert rendered_again(proj, project, regraded, "preview") == names
    assert rendered_again(proj, project, regraded, "render") == names
    assert rendered_again(proj, project, regraded, "render") == []


def test_lc_ac10_a_replaced_photo_is_rendered_again(env):
    """LC-AC10: another photo of the same name, also with the same size."""
    footage, proj = env
    project, frames = build(env, n=4)
    photo = footage / frames[2].file
    photo.write_bytes(b"damaged")
    rendered_again(proj, project, frames)
    photo.write_bytes(b"a good copy")
    assert rendered_again(proj, project, frames) == [photo.name]
    stat = photo.stat()
    os.utime(photo, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    assert rendered_again(proj, project, frames) == [photo.name]
    assert rendered_again(proj, project, frames) == []


@pytest.mark.parametrize("folder", ["preview", "render"])
@pytest.mark.parametrize("left", [b"", b"\xff", b"jp", b"jpg\x00\x00"])
def test_lc_ac10_an_image_that_is_not_whole_is_rendered_again(env, folder, left):
    """LC-AC10: empty, cut short, or with a zero-filled tail, beside a stamp that matches."""
    _, proj = env
    project, frames = build(env, n=3)
    rendered_again(proj, project, frames, folder)
    (proj / folder / f"{Path(frames[1].file).stem}.jpg").write_bytes(left)
    assert rendered_again(proj, project, frames, folder) == [frames[1].file]
    assert rendered_again(proj, project, frames, folder) == []


def test_cancel_stops_and_leaves_no_files(env):
    _, proj = env
    project, frames = build(env, n=12)
    flag = threading.Event()

    def hook(args, cancelled):  # the program is ended by the cancel
        flag.set()
        while not cancelled():
            time.sleep(0.005)
        raise guard.RunCancelled("cancelled")

    runner = Runner(hook=hook)

    def cancelled():
        return flag.is_set()

    with pytest.raises(guard.RunCancelled):
        render_frames(
            proj, project, frames, size=1080, quality=90, cancelled=cancelled, runner=runner
        )
    assert runner.running == 0
    assert len(runner.calls) == 0  # no frame had a success result
    assert list((proj / "render").glob("*.jpg")) == []
    assert list((proj / "cache").glob("*.jsonl")) == []  # the script files are gone


def test_failure_names_file_and_code(env):
    _, proj = env
    project, frames = build(env, n=12)
    runner = Runner(exit_code=3)
    with pytest.raises(LightCraftRenderError, match=r"IMG \d+\.ARW"):
        render_frames(proj, project, frames, size=1080, quality=90, runner=runner)
    assert len(runner.calls) < 12
    assert list((proj / "render").glob("*.jpg")) == []


def test_missing_output_is_an_error(env):
    _, proj = env
    project, frames = build(env, n=2)
    with pytest.raises(LightCraftRenderError, match="输出"):
        render_frames(proj, project, frames, size=1080, quality=90, runner=Runner(write=False))


def test_unset_cli_writes_and_calls_nothing(env, monkeypatch):
    footage, proj = env
    project, frames = build(env, n=3)
    for f in (proj / "settings").glob("*"):
        f.unlink()
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI")
    runner = Runner()
    with pytest.raises(LightCraftNotConfigured):
        render_frames(proj, project, frames, size=1080, quality=90, runner=runner)
    with pytest.raises(LightCraftNotConfigured):
        build_frames(proj, project, ["a"], [0.0], [0.0], runner=runner)
    assert runner.all_calls == []
    assert list((proj / "settings").iterdir()) == []


@pytest.mark.parametrize(
    "name",
    [
        "my shot 写真 1.ARW",
        pytest.param(
            'my "shot" 写真 1.ARW',
            marks=pytest.mark.skipif(sys.platform == "win32", reason='Windows forbids " in names'),
        ),
    ],
)
def test_runner_arguments(env, name):
    footage, proj = env
    project = Project(footage=footage, clip_range=(0, 0), keyframes={name: make_params(1.0)})
    frames = build_frames(proj, project, [name], [0.5], [0.0], runner=Runner())
    runner = Runner()
    render_frames(proj, project, frames, size=1080, quality=90, runner=runner)
    stem = Path(name).stem
    library = proj / "cache" / "render-library-0"
    assert all(args[1] == "run" and args[2] == "--library" for args, _ in runner.runs)
    assert all(args[3] == library and kwargs["cwd"] == proj for args, kwargs in runner.runs)
    exporting = [
        kwargs
        for args, kwargs in runner.runs
        if kwargs["outputs"] != [] and len(kwargs["outputs"]) > 1
    ]
    assert exporting == [{"outputs": [library, proj / "render" / f"{stem}.jpg"], "cwd": proj}]
    assert all(
        kwargs["outputs"] in ([], [library]) for _, kwargs in runner.runs if kwargs not in exporting
    )
    ((_, commands),) = [s for s in runner.libraries.scripts if s[1][-1]["command"] == "app.export"]
    export = commands[-1]["params"]
    assert export == {
        "path": str(proj / "render" / f"{stem}.jpg"),
        "ids": [1],
        "longEdge": 1080,
        "quality": 90,
    }
    passes = [[c["command"] for c in cmds] for _, cmds in runner.libraries.scripts]
    first = next(p for p in passes if p[0] == "library.select")
    assert first == ["library.select", "develop.merge", "develop.get"]  # pass 1, then pass 2
    assert (proj / "settings" / f"{stem}.json").exists()
    imports = [
        c["params"]
        for _, cmds in runner.libraries.scripts
        for c in cmds
        if c["command"] == "library.import"
    ]
    assert imports == [{"paths": [str(footage / name)], "mode": "add"}]  # the source photo
    assert runner.libraries.environments == [{"LIGHTCRAFT_PROFILE": "1"}]
    assert (proj / "render" / f"{stem}.jpg").exists()
    assert not list((proj / "cache").glob("*.jsonl"))


def test_frames_csv(env):
    footage, proj = env
    project, names, lum, exp = make_project(footage, n=12)
    project.keyframes[names[5]] = make_params(1.0)
    frames = build_frames(proj, project, names, lum, exp, runner=Runner())
    render_frames(proj, project, frames, size=1080, quality=90, runner=Runner())
    path = write_frames_csv(proj, frames)
    assert path == proj / "frames.csv"
    text = path.read_text(encoding="utf-8")
    assert text.splitlines()[0] == HEADER
    rows = list(csv.DictReader(text.splitlines()))
    assert len(rows) == 12
    for row in rows:
        settings = json.loads((proj / "settings" / f"{Path(row['file']).stem}.json").read_text())
        assert float(row["exposure"]) == settings["light"]["exposure"]
        assert row["is_keyframe"] == ("true" if row["position"] in ("0", "5", "11") else "false")


def test_level_uses_clip_range_only(env):
    footage, proj = env
    n = 40
    names = [f"f{i:03d}.ARW" for i in range(n)]
    keys = {names[10]: make_params(0.0), names[30]: make_params(0.0)}
    lum = [0.0] * n
    exp = [0.0] * n
    lum2 = list(lum)
    lum2[0], lum2[39] = 5.0, -5.0
    kwargs = dict(clip_range=(10, 30), keyframes=keys)
    a = build_frames(proj, Project(footage, **kwargs), names, lum, exp, runner=Runner())
    b = build_frames(proj, Project(footage, **kwargs), names, lum2, exp, runner=Runner())
    assert [f.corr for f in a] == [f.corr for f in b]
    assert [f.position for f in a] == list(range(10, 31))


def test_level_disabled_keeps_interpolated_exposure(env):
    footage, proj = env
    n = 12
    lum = [0.0] * 5 + [3.0] * 7
    project, names, _, exp = make_project(footage, n=n, level=LevelSettings(enabled=False))
    off = build_frames(proj, project, names, lum, exp, runner=Runner())
    project.level = LevelSettings(enabled=True)
    on = build_frames(proj, project, names, lum, exp, runner=Runner())
    assert [f.params["light"]["exposure"] for f in off] == pytest.approx(
        [2.0 * i / (n - 1) for i in range(n)]
    )
    assert any(f.corr != 0 for f in on)
    assert on[6].params["light"]["exposure"] != off[6].params["light"]["exposure"]


class NoRender:
    """A runner that fails the test on any call (LC-AC12: nothing is rendered for as-shot)."""

    def __call__(self, args, **kwargs):
        raise AssertionError(f"unexpected program call: {args}")


# (temp, tint, scale) of the recorded read-backs: skytree sunrise and fuji sunset (no scale)
AS_SHOT_READBACKS = [(4695, 11, "kelvin"), (6500, 0, None)]


@pytest.mark.parametrize(("temp", "tint", "scale"), AS_SHOT_READBACKS)
def test_as_shot_takes_the_read_back_values_without_a_render(env, temp, tint, scale):
    footage, proj = env
    n = 6
    names = [f"s{i}.ARW" for i in range(n)]
    keys = {}
    for name in (names[0], names[5]):
        params = make_params(0.0, mode="asShot", temp=temp, tint=tint)
        if scale is None:
            params["wb"].pop("scale", None)
        else:
            params["wb"]["scale"] = scale
        keys[name] = params
    project = Project(footage=footage, clip_range=(0, 5), keyframes=keys)
    events = []
    frames = build_frames(
        proj,
        project,
        names,
        [0.0] * n,
        [0.0] * n,
        runner=NoRender(),
        on_phase=lambda *event: events.append(event),
    )
    assert [e for e in events if e[0] == "whitebalance"] == [("whitebalance", 0, 0)]
    for frame in frames:
        wb = frame.params["wb"]
        assert (wb["mode"], wb["temp"], wb["tint"]) == ("custom", temp, tint)
        assert wb.get("scale") == scale
        assert ("scale" in wb) == (scale is not None)
        assert set(frame.params) == set(BASE)
    assert project.keyframes[names[0]]["wb"]["mode"] == "asShot"  # the stored key frame is intact
    assert not list(proj.rglob("wb_cache.json"))
    assert not list(proj.rglob("_wb_*"))


def test_as_shot_leaves_an_existing_wb_cache_alone_and_unused(env):
    footage, proj = env
    names = [f"s{i}.ARW" for i in range(3)]
    keys = {
        names[0]: make_params(0.0, mode="asShot", temp=4695, tint=11),
        names[2]: make_params(0.0, mode="asShot", temp=4695, tint=11),
    }
    cache = proj / "cache" / "wb_cache.json"
    old = json.dumps({names[0]: {"size": 3, "mtime_ns": 1, "temp": 9000.0, "tint": -50.0}})
    cache.write_text(old, encoding="utf-8")
    before = cache.read_bytes()
    project = Project(footage=footage, clip_range=(0, 2), keyframes=keys)
    frames = build_frames(proj, project, names, [0.0] * 3, [0.0] * 3, runner=NoRender())
    assert [(f.params["wb"]["temp"], f.params["wb"]["tint"]) for f in frames] == [(4695, 11)] * 3
    assert cache.read_bytes() == before
    assert [p.name for p in proj.rglob("wb_cache.json")] == ["wb_cache.json"]


@pytest.mark.parametrize("windows", [True, False])
def test_case_renamed_keyframe_is_resolved_and_checked(env, monkeypatch, windows):
    """A keyframe stored as `S0.ARW` on a photo now named `s0.arw` is still in range."""
    footage, proj = env
    monkeypatch.setattr(guard, "WINDOWS", windows)
    names = ["s0.arw", "s1.ARW", "s2.ARW"]
    stored = "S0.ARW"
    keys = {
        stored: make_params(0.0, mode="asShot", temp=5000, tint=7),
        "s2.ARW": make_params(1.0),
    }
    project = Project(footage=footage, clip_range=(0, 2), keyframes=keys)
    frames = build_frames(proj, project, names, [0.0] * 3, [0.0] * 3, runner=NoRender())
    assert frames[0].params["wb"]["mode"] == "custom"
    assert (frames[0].params["wb"]["temp"], frames[0].params["wb"]["tint"]) == (5000, 7)
    broken = copy.deepcopy(keys)
    del broken[stored]["wb"]
    with pytest.raises(LightCraftFormatError, match=stored):
        build_frames(
            proj,
            Project(footage=footage, clip_range=(0, 2), keyframes=broken),
            names,
            [0.0] * 3,
            [0.0] * 3,
            runner=Runner(),
        )
