"""WF-AC6: the headless `run` command (spec 04 WF-R7) with stand-ins for EXIF, the decoder and
`lightcraft-cli`, synthetic frames and the real ffmpeg (ffmpeg and ffprobe must be installed)."""

import asyncio
import copy
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from mcp import Client
from PIL import Image

import lapse.__main__ as entry
from lapse import export, guard, headless, lock, mcp_server, render
from lapse.core.grading import GradeChange
from lapse.core.project import from_dict
from lapse.core.visual import apply_lut
from lapse.core.workflow import Change, Status
from lapse.deflicker import load_lut
from lapse.i18n import t
from lapse.project import create, save
from tests.lc_info import info_reply
from tests.lc_libraries import (
    Libraries,
    LookPrograms,
    catalog_answer,
    is_render_library,
    profile_command,
)

FIXTURE = Path(__file__).parent / "fixtures" / "lightcraft" / "develop_get_custom.json"
RECORDED = json.loads(FIXTURE.read_text(encoding="utf-8"))["result"]  # 0.23.0: `scale: kelvin`


def relative(structure, as_shot=False):
    """A relative-scale read-back (LC-R14, LC-R15 act only on it) made from a recorded one: no
    `wb.scale`, tint 0 as the 0.21.1 recording had it; with ``as_shot`` the neutral 6500 / 0."""
    result = copy.deepcopy(structure)
    del result["wb"]["scale"]
    result["wb"]["tint"] = 0.0
    if as_shot:
        result["wb"].update(mode="asShot", temp=6500.0)
    return result


BASE = RECORDED  # what the stand-in CLI gives as the camera default and read-back (kelvin scale)
START = datetime(2026, 1, 1, 5, 0, 0)
# Frames 0-3 and 34-35 are stray runs around the long run 4-33 (30 frames).
GAPS_AFTER = {3, 33}
FOLDER_FRAMES = 36
SUGGESTED = (4, 33)


class Rig:
    """The stand-ins, and what they saw."""

    def __init__(self, footage):
        self.footage = footage
        self.project_in_lapse = False
        self.calls = []
        self.catalog = {}
        self.gradings = {}
        self.jumps = {}
        self.fail_render_in = None
        self.portrait = False
        self.result = None
        self.render_libraries = Libraries(
            footage, self.write_image, lambda args, cwd, outputs: self.calls.append((args, cwd))
        )
        self.render_libraries.fail_export = lambda out: self.fail_render_in == out.parent.name
        self.default_grading = BASE  # the camera default and the read-back of an ungraded photo
        # the as-shot (temp, tint) LightCraft reads from a photo it imports into the temporary
        # library (kelvin scale); a photo not named here has the camera default's
        self.as_shot: dict[str, tuple[float, float]] = {}
        self.probe_relative: set[str] = set()  # photos read back without `scale` (inconsistent)
        self.probe_fail: set[str] = set()  # photos LightCraft cannot open on that import
        self.probed: list[list[str]] = []  # the photos of each import into a temporary library
        self.probe_ids: dict[str, dict[str, int]] = {}  # temporary library -> name -> id
        self.look_programs = LookPrograms(self.write_image)
        self.profiles: dict[str, dict] = {}  # profiles of the other libraries, by library
        self.version = "0.23.0"
        self.lenses = 0
        self.lens_state = "idle"

    def times(self, index):
        seconds = 2 * index + 58 * sum(1 for g in GAPS_AFTER if g < index)
        return START + timedelta(seconds=seconds)

    def reader(self, path):
        index = int(Path(path).stem[3:])
        return {
            "EXIF DateTimeOriginal": self.times(index).strftime("%Y:%m:%d %H:%M:%S"),
            "EXIF ExposureTime": "1/100",
            "EXIF FNumber": "8",
            "EXIF ISOSpeedRatings": "100",
            "EXIF ExposureProgram": "Manual",
            "Image Model": self.look_programs.model_of(Path(path).name),
        }

    def decoder(self, path):
        index = int(Path(path).stem[3:])
        return np.full((12, 16, 3), 0.1 + 0.001 * (index % 3), np.float32), [2.0, 1.0, 1.5, 1.0]

    def brightness(self, index):
        return 120 + index % 2 + self.jumps.get(index, 0)

    def __call__(self, args, *, outputs, cwd, cancelled=None, env=None, on_line=None):
        self.calls.append((list(args), Path(cwd)))
        info = info_reply(args, self.version, self.lenses, self.lens_state)
        if info is not None:
            return info
        if args[1] == "render":
            if "--settings" in args:  # a trial render of LC-R15
                return self.render(args)
            return self.look_programs.render(args, env)
        if args[1] == "calibrate":
            return self.look_programs.calibrate(args)
        libraries = self.render_libraries.answer(args, on_line, env, cancelled, outputs)
        if libraries is not None:
            return libraries
        command = args[4]
        result = {}
        if Path(str(args[3])).name == "lightcraft-migrate-tmp":
            return self.temporary_library(args, command)
        if command in ("profile.import", "profiles.camera"):
            params = json.loads(args[5]) if len(args) > 5 else {}
            result = profile_command(self.profiles.setdefault(str(args[3]), {}), command, params)
        elif command == "library.xmpPreferences":
            result = {"autoWrite": False, "naming": "stem"}
        elif command == "library.import":
            result = {"imported": [7], "duplicates": [], "failed": [], "scanned": 1, "sidecars": 0}
        elif command == "catalog.query":
            photos = [{"id": i, "fileName": n, "rating": 4} for n, i in self.catalog.items()]
            params = json.loads(args[5]) if len(args) > 5 else {}
            result = catalog_answer(photos, params)  # the window's step 3 opened them (LC-R13)
        elif command == "develop.get":
            result = self.gradings.get(json.loads(args[5])["id"], self.default_grading)
        stdout = (json.dumps({"ok": True, "result": result}) + "\n").encode()
        return subprocess.CompletedProcess(args, 0, stdout, b"")

    def temporary_library(self, args, command):
        """The library `lc_migrate.probe_photos` makes: what is imported is listed by name and
        read as `default_grading` with the photo's own as-shot white balance."""
        held = self.probe_ids.setdefault(str(args[3]), {})
        result = {}
        if command == "library.xmpPreferences":
            result = {"autoWrite": False, "naming": "stem"}
        elif command == "library.import":
            paths = json.loads(args[5])["paths"]
            names = [Path(path).name for path in paths]
            self.probed.append(names)
            failed = [
                [p, "cut short"] for p, n in zip(paths, names, strict=True) if n in self.probe_fail
            ]
            names = [name for name in names if name not in self.probe_fail]
            for name in names:
                held.setdefault(name, 1000 + len(held))
            ids = [held[name] for name in names]
            result = {"imported": ids, "duplicates": [], "failed": failed, "scanned": len(ids)}
            result["sidecars"] = 0
        elif command == "catalog.query":
            photos = [{"id": i, "fileName": n} for n, i in held.items()]
            result = catalog_answer(photos, json.loads(args[5]) if len(args) > 5 else {})
        elif command == "develop.get":
            name = next(n for n, i in held.items() if i == json.loads(args[5])["id"])
            # as before the probe had a library of its own: a photo that has a grading looks like it
            camera_default = self.gradings.get(
                7, self.default_grading
            )  # 7: the first frame's import
            result = copy.deepcopy(self.gradings.get(self.catalog.get(name), camera_default))
            if name in self.as_shot:
                result["wb"]["temp"], result["wb"]["tint"] = self.as_shot[name]
            if name in self.probe_relative:
                result["wb"].pop("scale", None)
        stdout = (json.dumps({"ok": True, "result": result}) + "\n").encode()
        return subprocess.CompletedProcess(args, 0, stdout, b"")

    def render(self, args):
        out = Path(args[args.index("-o") + 1])
        if self.fail_render_in == out.parent.name:
            return subprocess.CompletedProcess(args, 1, b"", b"boom")
        self.write_image(out, Path(args[2]).name, 0, 95)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    def write_image(self, out, file_name, long_edge, quality):
        """What `render` (a trial) and `app.export` make for the photo ``file_name``."""
        x = np.linspace(0, 40, 96)[None, :, None]
        gray = self.brightness(int(Path(file_name).stem[3:])) + x
        image = np.broadcast_to(gray, (64, 96, 3)).astype(np.uint8)
        if self.portrait:
            image = image.transpose(1, 0, 2)
        Image.fromarray(np.ascontiguousarray(image), "RGB").save(out, quality=95)

    def calls_of(self, command):
        """The calls of one command. "render" is every frame rendered, as an old `render` call:
        the trial renders of LC-R15 and each frame an `app.export` made (`args[0]` is "export")."""
        if command == "look_render":  # the probe renders and the DNG of the fixed profile
            return [a for a, _ in self.calls if a[1] == "render" and "--settings" not in a]
        if command == "calibrate":
            return [a for a, _ in self.calls if a[1] == "calibrate"]
        if command == "render":
            return [a for a, _ in self.calls if a[1] == "render" and "--settings" in a]
        # the throwaway library of the migration check is not the project's
        return [
            a
            for a, _ in self.calls
            if a[1] == "run"
            and len(a) > 4
            and a[4] == command
            and Path(a[3]).name != "lightcraft-migrate-tmp"
            and not is_render_library(a)  # the render libraries are the batch's, see `libraries`
        ]

    def render_names(self, folder):
        return sorted(
            Path(a[a.index("-o") + 1]).name.replace(".part", "")
            for a in self.calls_of("render")
            if Path(a[a.index("-o") + 1]).parent.name == folder
        )


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    footage = tmp_path / "footage"
    footage.mkdir()
    for i in range(FOLDER_FRAMES):
        (footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    stand_in = Rig(footage)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
    monkeypatch.delenv("LAPSE_FFMPEG", raising=False)

    def run_with_stand_ins(options, **kwargs):
        stand_in.result = headless.run_headless(
            options,
            reader=stand_in.reader,
            decoder=stand_in.decoder,
            runner=stand_in,
            **kwargs,
        )
        return stand_in.result

    monkeypatch.setattr(entry, "run_headless", run_with_stand_ins)
    before = listing(footage)
    yield stand_in
    if stand_in.project_in_lapse:
        before, after = outside_lapse(before), outside_lapse(listing(footage))
    else:
        after = listing(footage)
    assert after == before


def outside_lapse(files):
    return {name: value for name, value in files.items() if not name.startswith(".lapse/")}


def go(rig, tmp_path, *extra, project=None, output=None):
    project = project or tmp_path / "proj"
    output = output or tmp_path / "out" / "x.mp4"
    output.parent.mkdir(exist_ok=True)
    return entry.main(
        ["run", str(rig.footage), "--project", str(project), "-o", str(output), *extra]
    )


def probe_frames(path):
    out = subprocess.run(
        [
            shutil.which("ffprobe"),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-count_frames",
            "-show_entries",
            "stream=nb_read_frames",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        check=True,
    )
    return int(json.loads(out.stdout)["streams"][0]["nb_read_frames"])


def listing(folder):
    return {
        p.relative_to(folder).as_posix(): (
            p.stat().st_size,
            hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def load_project(tmp_path, name="proj"):
    data = json.loads((tmp_path / name / "project.json").read_text(encoding="utf-8"))
    return from_dict(data)


def test_help_and_version(capsys):
    with pytest.raises(SystemExit) as stop:
        entry.main(["run", "--help"])
    assert stop.value.code == 0
    text = capsys.readouterr().out
    for word in (
        "footage",
        "--project",
        "-o",
        "--range",
        "--level",
        "--deflicker",
        "--resolution",
        "--aspect",
        "--crop-position",
        "--fps",
        "--crf",
        "--engine",
    ):
        assert word in text
    with pytest.raises(SystemExit):
        entry.main(["--version"])
    assert capsys.readouterr().out.startswith("lapse ")


@pytest.mark.parametrize(
    "bad",
    [
        ["--deflicker", "maybe"],
        ["--range", "5"],
        ["--range", "9,3"],
        ["--level", "150"],
        ["--crf", "40"],
        ["--fps", "60"],
        ["--resolution", "8k"],
        ["--aspect", "4:3"],
        ["--crop-position", "1.5"],
        ["--crop-position", "nan"],
        ["--crop-position", "left"],
        ["--engine", "cloud"],
    ],
)
def test_bad_arguments_exit_2_with_no_work(bad, tmp_path, capsys, rig):
    project = tmp_path / "p"
    with pytest.raises(SystemExit) as stop:
        entry.main(["run", str(rig.footage), "--project", str(project), "-o", "x.mp4", *bad])
    assert stop.value.code == 2
    assert capsys.readouterr().out == ""
    assert not project.exists()
    assert rig.calls == []


def test_missing_option_exits_2(tmp_path, rig):
    with pytest.raises(SystemExit) as stop:
        entry.main(["run", str(rig.footage), "--project", str(tmp_path / "proj")])  # no -o
    assert stop.value.code == 2


def test_order_range_and_frame_count(rig, tmp_path, capsys):
    before = listing(rig.footage)
    assert go(rig, tmp_path) == 0
    lines = capsys.readouterr().out.splitlines()
    marks = [ln for ln in lines if re.match(r"步骤 \d/7 ", ln)]
    assert len(marks) == 14
    for n, name in enumerate(headless.STEP_NAMES, start=1):
        assert marks[2 * n - 2] == f"步骤 {n}/7 {name}: 开始"
        assert marks[2 * n - 1].startswith(f"步骤 {n}/7 {name}: 完成")
    start = lines.index(marks[-1])
    summary = lines[start + 1 :]
    assert summary[0] == "摘要"
    text = "\n".join(summary)
    assert f"帧数: {SUGGESTED[1] - SUGGESTED[0] + 1}" in text
    assert "剪辑范围: 4–33" in text
    for label in ("关键帧", "level 修正范围", "去闪前最高分", "去闪后最高分", "输出文件", "用时"):
        assert label in text
    assert probe_frames(tmp_path / "out" / "x.mp4") == 30 < FOLDER_FRAMES
    assert "杂散帧 6 帧" in marks[1]
    assert listing(rig.footage) == before


def test_project_in_footage_lapse_changes_nothing_else(rig, tmp_path):
    def stamped(folder):
        return {
            p.relative_to(folder).as_posix(): (p.stat().st_mtime_ns, p.stat().st_size)
            for p in sorted(folder.rglob("*"))
            if p.is_file() and not p.relative_to(folder).as_posix().startswith(".lapse/")
        }

    rig.project_in_lapse = True
    before, contents = stamped(rig.footage), outside_lapse(listing(rig.footage))
    assert go(rig, tmp_path, project=rig.footage / ".lapse") == 0
    assert (rig.footage / ".lapse" / "project.json").is_file()
    assert stamped(rig.footage) == before
    assert outside_lapse(listing(rig.footage)) == contents


def test_explicit_range(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--range", "2,13") == 0
    assert "剪辑范围: 2–13" in capsys.readouterr().out
    assert probe_frames(tmp_path / "out" / "x.mp4") == 12
    assert load_project(tmp_path).clip_range == (2, 13)
    rows = (tmp_path / "proj" / "frames.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 13
    names = {f"DSC{i:04d}.jpg" for i in range(2, 14)}
    assert set(rig.render_names("render")) == names
    assert len(rig.calls_of("render")) == 24


def test_smooth_frames_skip_deflicker_and_on_runs_it(rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    out = capsys.readouterr().out
    assert "不需要" in out and "未执行" in out
    proj = tmp_path / "proj"
    assert not list((proj / "deflicker").glob("*.npy"))
    assert not (proj / "render" / "lut").exists()
    assert load_project(tmp_path).workflow.status(6) is Status.NOT_NEEDED
    assert go(rig, tmp_path, "--deflicker", "on") == 0
    assert len(list((proj / "deflicker").glob("*.npy"))) == 30
    assert len(list((proj / "render" / "lut").glob("*.jpg"))) == 30
    assert load_project(tmp_path).workflow.status(6) is Status.DONE


def test_deflicker_run_records_the_parameter_basis_for_staleness(rig, tmp_path):
    assert go(rig, tmp_path, "--deflicker", "on") == 0
    project = load_project(tmp_path)
    assert project.workflow.status(6) is Status.DONE
    assert not project.workflow.is_stale(6)
    assert project.workflow.steps[6].basis[Change.DEFLICKER_PARAMS] == (0.04, 7, 100.0)
    project.workflow.set_input(Change.DEFLICKER_PARAMS, (7, 100.0))
    assert project.workflow.stale_causes(6) == []
    project.workflow.set_input(Change.DEFLICKER_PARAMS, (8, 100.0))
    assert project.workflow.stale_causes(6) == [Change.DEFLICKER_PARAMS]


def old_record_project(tmp_path, **deflicker):
    """A finished deflicker project rewritten as an old file: step 6 holds no threshold.

    The given settings replace the project's and the current input, as the app stores them.
    """
    path = tmp_path / "proj" / "project.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    basis = data["workflow"]["steps"]["6"]["basis"]
    assert basis[Change.DEFLICKER_PARAMS.name] == {"$tuple": [0.04, 7, 100.0]}
    basis[Change.DEFLICKER_PARAMS.name] = {"$tuple": [7, 100.0]}
    data["deflicker"].update(deflicker)
    now = {"threshold": 0.04, "radius": 7, "strength": 100.0} | deflicker
    data["workflow"]["inputs"][Change.DEFLICKER_PARAMS.name] = {
        "$tuple": [now["threshold"], now["radius"], now["strength"]]
    }
    path.write_text(json.dumps(data), encoding="utf-8")


def step_6_state(capsys, tmp_path):
    capsys.readouterr()
    assert entry.main(["status", str(tmp_path / "proj"), "--json"]) == 0
    return json.loads(capsys.readouterr().out)["steps"][5]["state"]


def test_threshold_change_on_an_old_record_keeps_step_6_done(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--deflicker", "on") == 0
    old_record_project(tmp_path, threshold=0.06)
    assert step_6_state(capsys, tmp_path) == "已完成"
    assert go(rig, tmp_path, "--from", "7") == 0


def test_radius_change_on_an_old_record_makes_step_6_stale(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--deflicker", "on") == 0
    old_record_project(tmp_path, radius=9)
    assert step_6_state(capsys, tmp_path) == "已过期"
    refused(rig, tmp_path, capsys, "--from", "7", step=6, text="已过期")


def test_jump_triggers_auto_and_lowers_score(rig, tmp_path):
    rig.jumps = {18: 30}
    assert go(rig, tmp_path) == 0
    result = rig.result
    assert result.deflicker_ran
    assert result.top_before.score > 0.04
    assert result.top_after.score < result.top_before.score


def test_jump_with_deflicker_off_does_not_run(rig, tmp_path, capsys):
    rig.jumps = {18: 30}
    assert go(rig, tmp_path, "--deflicker", "off") == 0
    assert not rig.result.deflicker_ran
    assert not list((tmp_path / "proj" / "deflicker").glob("*.npy"))
    assert load_project(tmp_path).workflow.status(6) is Status.NOT_DONE


def test_lut_frames_feed_the_encoder_once(rig, tmp_path, monkeypatch):
    rig.jumps = {18: 30}
    seen = []
    real = headless.encode_mp4
    monkeypatch.setattr(
        headless,
        "encode_mp4",
        lambda frames, *a, **k: (seen.append(list(frames)), real(frames, *a, **k))[1],
    )
    proj = tmp_path / "proj"
    assert go(rig, tmp_path) == 0
    assert seen[0] == [proj / "render" / "lut" / f"DSC{i:04d}.jpg" for i in range(4, 34)]
    render = proj / "render"
    plain = {p.name: p.read_bytes() for p in render.glob("*.jpg")}
    source = np.asarray(Image.open(render / "DSC0018.jpg").convert("RGB"))
    expected = apply_lut(source, load_lut(proj / "deflicker", 18))
    fixed = np.asarray(Image.open(render / "lut" / "DSC0018.jpg").convert("RGB"))
    assert np.abs(fixed.astype(int) - expected.astype(int)).mean() <= 2
    first_pass = [(render / "lut" / f"DSC{i:04d}.jpg").read_bytes() for i in range(4, 34)]
    assert go(rig, tmp_path) == 0
    assert {p.name: p.read_bytes() for p in render.glob("*.jpg")} == plain
    assert [(render / "lut" / f"DSC{i:04d}.jpg").read_bytes() for i in range(4, 34)] == first_pass
    assert len(rig.calls_of("render")) == 60


def probe_size(path):
    out = subprocess.run(
        [
            shutil.which("ffprobe"),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        check=True,
    )
    stream = json.loads(out.stdout)["streams"][0]
    return stream["width"], stream["height"]


@pytest.mark.parametrize("jump", [False, True])
def test_portrait_frames_give_portrait_output(rig, tmp_path, jump):
    rig.portrait = True
    if jump:
        rig.jumps = {18: 30}
    assert go(rig, tmp_path, "--resolution", "1080p") == 0
    assert rig.result.deflicker_ran is jump
    out = tmp_path / "out" / "x.mp4"
    assert probe_size(out) == (1080, 1920)
    assert probe_frames(out) == SUGGESTED[1] - SUGGESTED[0] + 1
    proj = tmp_path / "proj"
    if jump:
        with Image.open(proj / "render" / "lut" / "DSC0018.jpg") as lut:
            assert lut.size == (64, 96)
    assert load_project(tmp_path).export.size == (1920, 1080)


def test_aspect_and_crop_position_are_applied_and_kept(rig, tmp_path):
    out = tmp_path / "out" / "x.mp4"
    assert go(rig, tmp_path, "--aspect", "9:16", "--crop-position", "0.2") == 0
    assert probe_size(out) == (1080, 1920)
    export = load_project(tmp_path).export
    assert (export.aspect, export.crop_position) == ("9:16", 0.2)
    # the 3:2 frames of an upright film are rendered larger, so the crop is not enlarged
    renders = [a for a in rig.calls_of("render") if "render" in Path(a[a.index("-o") + 1]).parts]
    assert {a[a.index("--size") + 1] for a in renders} == {"2880"}
    assert go(rig, tmp_path, "--from", "7", "--aspect", "1:1") == 0
    assert probe_size(out) == (1080, 1080)
    project = load_project(tmp_path)
    assert (project.export.aspect, project.export.crop_position) == ("1:1", 0.2)
    assert project.workflow.stale_steps() == set()


def assert_failed(tmp_path, capsys, code, step, name):
    err = capsys.readouterr().err
    assert code == 1
    assert f"步骤 {step} 失败: {name}" in err
    target = tmp_path / "out"
    assert sorted(p.name for p in target.iterdir()) == []


def test_failure_preview_render(rig, tmp_path, capsys):
    rig.fail_render_in = "preview"
    code = go(rig, tmp_path)
    out = capsys.readouterr()
    assert code == 1
    assert "步骤 5 失败: 视觉预览" in out.err and "DSC" in out.err
    assert "步骤 6/7" not in out.out and "步骤 7/7" not in out.out
    assert list((tmp_path / "out").iterdir()) == []


def test_failure_ffmpeg(rig, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("LAPSE_FFMPEG", sys.executable)
    assert_failed(tmp_path, capsys, go(rig, tmp_path), 7, "渲染导出")


def test_failure_fallback_engine_writes_nothing_in_step_7(rig, tmp_path, capsys):
    code = go(rig, tmp_path, "--engine", "fallback")
    assert_failed(tmp_path, capsys, code, 7, "渲染导出")
    assert list((tmp_path / "proj" / "render").glob("*.jpg")) == []


def test_failure_lightcraft_not_configured(rig, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI")
    monkeypatch.setattr(entry, "load_env_local", lambda: None)
    assert_failed(tmp_path, capsys, go(rig, tmp_path), 3, "LightCraft 编辑")


def test_existing_target_survives_a_failure_before_step_7(rig, tmp_path, capsys):
    target = tmp_path / "out" / "x.mp4"
    target.parent.mkdir()
    target.write_bytes(b"old")
    rig.fail_render_in = "preview"
    assert go(rig, tmp_path, output=target) == 1
    assert target.read_bytes() == b"old"


def test_keyframes_default_to_base_and_transition_equals_base(rig, tmp_path):
    assert go(rig, tmp_path, "--level", "0") == 0
    project = load_project(tmp_path)
    assert {SUGGESTED[0], SUGGESTED[1]} <= {int(n[3:7]) for n in project.keyframes}
    assert all(params == BASE for params in project.keyframes.values())
    assert len(rig.calls_of("develop.get")) == 1
    for i in range(4, 34):
        settings = json.loads(
            (tmp_path / "proj" / "settings" / f"DSC{i:04d}.json").read_text("utf-8")
        )
        assert settings["light"]["exposure"] == BASE["light"]["exposure"]
    assert rig.result.level_min == rig.result.level_max == 0


def test_second_run_makes_no_base_call(rig, tmp_path):
    assert go(rig, tmp_path) == 0
    assert go(rig, tmp_path) == 0
    assert len(rig.calls_of("develop.get")) == 1


def test_read_back_replaces_only_catalogued_keyframes(rig, tmp_path):
    """KF-R6: the ones that were never graded lose the camera default, they take no part."""
    assert go(rig, tmp_path) == 0
    before = load_project(tmp_path).keyframes
    names = sorted(before)
    graded = copy.deepcopy(BASE)
    graded["light"]["exposure"] = 1.5
    rig.catalog = {names[0]: 11}
    rig.gradings = {11: graded}
    assert go(rig, tmp_path) == 0
    after = load_project(tmp_path).keyframes
    assert after[names[0]] == graded
    assert all(before[n] == BASE and after[n] == {} for n in names[1:])
    assert len(rig.calls_of("develop.get")) == 2


def test_existing_keyframes_are_kept(rig, tmp_path):
    assert go(rig, tmp_path) == 0
    project = load_project(tmp_path)
    custom = copy.deepcopy(BASE)
    custom["light"]["exposure"] = 0.7
    project.keyframes = {"DSC0010.ARW": custom}
    headless.save(tmp_path / "proj", project)
    assert go(rig, tmp_path) == 0
    assert load_project(tmp_path).keyframes == {"DSC0010.ARW": custom}


def test_level_default_prints_real_range(rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    result = rig.result
    rows = (tmp_path / "proj" / "frames.csv").read_text(encoding="utf-8").splitlines()[1:]
    corr = [float(row.split(",")[3]) for row in rows]
    assert min(corr) < max(corr)
    assert result.level_min == pytest.approx(min(corr))
    assert result.level_max == pytest.approx(max(corr))


def test_relative_paths(rig, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "o").mkdir()
    code = entry.main(["run", str(rig.footage), "--project", "rel-proj", "-o", "o/y.mp4"])
    assert code == 0
    assert (tmp_path / "o" / "y.mp4").is_file()
    assert (tmp_path / "rel-proj" / "project.json").is_file()
    for args, cwd in rig.calls:
        assert cwd.is_absolute()
        if args[1] == "run" and args[2] == "--library":
            assert Path(args[3]).is_absolute()


def test_rerun_makes_no_render_call(rig, tmp_path):
    assert go(rig, tmp_path) == 0
    renders = len(rig.calls_of("render"))
    assert go(rig, tmp_path) == 0
    assert len(rig.calls_of("render")) == renders
    assert probe_frames(tmp_path / "out" / "x.mp4") == 30


def test_headless_module_conventions():
    text = (Path(headless.__file__)).read_text(encoding="utf-8")
    assert "subprocess" not in text
    assert not re.search(r"guard.* as ", text)


def stored(tmp_path):
    project = load_project(tmp_path)
    return project.clip_range, project.level.strength, project.export.fps


def test_rerun_without_options_keeps_stored_settings(rig, tmp_path, capsys):
    """WF-AC8: a stored range, strength and frame rate survive a run without options."""
    assert go(rig, tmp_path, "--range", "2,13", "--level", "40", "--fps", "24") == 0
    capsys.readouterr()
    assert go(rig, tmp_path) == 0
    assert "剪辑范围: 2–13" in capsys.readouterr().out
    assert stored(tmp_path) == ((2, 13), 40.0, 24)
    assert probe_frames(tmp_path / "out" / "x.mp4") == 12


def test_rerun_with_given_options_overrides_and_keeps_the_rest(rig, tmp_path):
    """WF-AC8: given options win and are stored."""
    assert go(rig, tmp_path, "--range", "2,13", "--level", "40", "--fps", "24") == 0
    assert go(rig, tmp_path, "--range", "5,10", "--level", "70") == 0
    assert stored(tmp_path) == ((5, 10), 70.0, 24)
    assert probe_frames(tmp_path / "out" / "x.mp4") == 6


def test_given_default_values_override_stored(rig, tmp_path):
    assert go(rig, tmp_path, "--range", "2,13", "--level", "40", "--fps", "24") == 0
    assert go(rig, tmp_path, "--level", "100", "--fps", "30") == 0
    assert stored(tmp_path) == ((2, 13), 100.0, 30)


def test_output_is_utf8_under_a_non_utf8_locale(tmp_path):
    """WF-AC8: the output bytes are UTF-8 under a non-UTF-8 locale."""
    footage = tmp_path / "photos"
    footage.mkdir()
    (footage / "DSC0001.ARW").write_bytes(b"raw")
    guard.init([footage])
    (tmp_path / "other").mkdir()
    create(tmp_path / "proj", tmp_path / "other")  # of another folder: step 1 fails at once
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONIOENCODING", "LC_ALL", "LANG", "LC_CTYPE")
    }
    env.update({"PYTHONUTF8": "0", "LC_ALL": "C"})
    done = subprocess.run(
        [sys.executable, "-m", "lapse", "run", str(footage)]
        + ["--project", str(tmp_path / "proj"), "-o", str(tmp_path / "x.mp4")],
        capture_output=True,
        env=env,
        cwd=Path(__file__).parent.parent,
    )
    assert done.returncode == 1
    assert "步骤 1/7 打开文件夹: 开始" in done.stdout.decode("utf-8")
    assert "步骤 1 失败" in done.stderr.decode("utf-8")


# WF-R7 staged runs, status, JSON output, cancel and the project lock (WF-AC9 to WF-AC15)


def test_stage_split_run_equals_full_run(rig, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    target = out / "x.mp4"
    split, full = tmp_path / "split", tmp_path / "full"
    args = ["run", str(rig.footage), "-o", str(target), "--project"]
    assert entry.main([*args, str(split), "--to", "3"]) == 0
    assert not target.exists()
    assert entry.main([*args, str(split), "--from", "4"]) == 0
    split_mp4 = target.read_bytes()
    target.unlink()
    assert entry.main([*args, str(full)]) == 0
    assert split_mp4 == target.read_bytes()
    assert listing(split) == listing(full)
    assert load_project(tmp_path, "split").workflow.status(7) is Status.DONE
    assert not (split / "lapse.lock").exists()


def test_stage_summary_has_only_existing_fields(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--to", "3") == 0
    out = capsys.readouterr().out
    assert "步骤 4/7" not in out
    assert "剪辑范围: 4–33" in out and "关键帧" in out
    for absent in ("帧数", "level", "去闪", "输出文件"):
        assert absent not in out
    assert "用时" in out


def refused(rig, tmp_path, capsys, *extra, step, text):
    before = listing(tmp_path)
    assert go(rig, tmp_path, *extra) == 2
    err = capsys.readouterr().err
    assert f"步骤 {step}" in err and text in err
    assert listing(tmp_path) == before
    assert not (tmp_path / "proj" / "lapse.lock").exists()


def test_stage_refuses_when_step_3_never_ran(rig, tmp_path, capsys):
    """WF-AC10: `--from 4` before step 3 ran."""
    assert go(rig, tmp_path, "--to", "2") == 0
    capsys.readouterr()
    refused(rig, tmp_path, capsys, "--from", "4", step=3, text="需要先执行")
    refused(rig, tmp_path, capsys, "--from", "5", step=3, text="需要先执行")


def test_stage_refuses_a_missing_project(rig, tmp_path, capsys):
    refused(rig, tmp_path, capsys, "--from", "2", step=1, text="需要先执行")
    assert not (tmp_path / "proj").exists()


def test_stage_refuses_a_stale_step(rig, tmp_path, capsys):
    """WF-AC10: `--from 5` with step 4 stale."""
    assert go(rig, tmp_path) == 0
    assert go(rig, tmp_path, "--range", "5,10", "--to", "1") == 0
    capsys.readouterr()
    for first in ("5", "6", "7"):
        refused(rig, tmp_path, capsys, "--from", first, step=4, text="已过期")


def test_stage_not_needed_step_6_satisfies_step_7(rig, tmp_path):
    assert go(rig, tmp_path, "--to", "6") == 0
    assert load_project(tmp_path).workflow.status(6) is Status.NOT_NEEDED
    assert go(rig, tmp_path, "--from", "7") == 0
    assert (tmp_path / "out" / "x.mp4").is_file()


def set_threshold(tmp_path, value):
    """As the window stores it."""
    project = load_project(tmp_path)
    guard.init([project.footage])
    project.deflicker.threshold = value
    project.workflow.set_input(Change.DEFLICKER_PARAMS, (value, 7, 100.0))
    save(tmp_path / "proj", project)


@pytest.mark.parametrize("what", ["grade", "threshold", "photo"])
def test_stage_not_needed_step_6_goes_stale_when_what_it_was_judged_on_changes(
    rig, tmp_path, capsys, what
):
    """WF-R5: steps 3 to 5 again make a jump, and step 7 must not export it without a word."""
    assert go(rig, tmp_path) == 0
    assert load_project(tmp_path).workflow.status(6) is Status.NOT_NEEDED
    photo = rig.footage / "DSC0018.ARW"
    was = photo.read_bytes()
    if what == "threshold":
        set_threshold(tmp_path, 0.005)
    elif what == "photo":
        rig.jumps = {18: 30}
        photo.write_bytes(b"another photo of the same name")
        assert go(rig, tmp_path, "--to", "5") == 0
    else:
        keys = sorted(load_project(tmp_path).keyframes)
        rig.catalog = {name: 10 + i for i, name in enumerate(keys)}
        rig.gradings = {10: copy.deepcopy(BASE) | {"light": BASE["light"] | {"exposure": 2.0}}}
        rig.jumps = {18: 30}
        assert go(rig, tmp_path, "--from", "3", "--to", "5") == 0
    assert step_6_state(capsys, tmp_path) == "已过期"
    refused(rig, tmp_path, capsys, "--from", "7", step=6, text="已过期")
    assert go(rig, tmp_path, "--from", "6") == 0
    assert rig.result.deflicker_ran
    assert not load_project(tmp_path).workflow.stale_steps()
    photo.write_bytes(was)  # the fixture checks that the run changed no photo


def test_an_old_not_needed_without_a_basis_is_judged_again(rig, tmp_path, capsys):
    """A project of an older Lapse does not say what 不需要 was judged on."""
    assert go(rig, tmp_path) == 0
    path = tmp_path / "proj" / "project.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["workflow"]["steps"]["6"]["basis"] = {}
    path.write_text(json.dumps(data), encoding="utf-8")
    assert step_6_state(capsys, tmp_path) == "已过期"
    assert go(rig, tmp_path, "--from", "6") == 0
    assert step_6_state(capsys, tmp_path) == "不需要"


@pytest.mark.parametrize("folder", ["preview", "render"])
def test_a_damaged_picture_does_not_block_the_project(rig, tmp_path, capsys, folder):
    """An empty file beside a valid stamp: the step that makes it makes it again, and a later step
    names the photo and that step."""
    assert go(rig, tmp_path) == 0
    film = (tmp_path / "out" / "x.mp4").read_bytes()
    (tmp_path / "proj" / folder / "DSC0018.jpg").write_bytes(b"")
    if folder == "preview":
        capsys.readouterr()
        assert go(rig, tmp_path, "--from", "7") == 1
        assert "DSC0018.ARW 的视觉预览图缺失或打不开，需要重跑步骤 5" in capsys.readouterr().err
        assert go(rig, tmp_path, "--from", "5") == 0
    else:
        assert go(rig, tmp_path, "--from", "7") == 0
    assert (tmp_path / "out" / "x.mp4").read_bytes() == film


def test_stage_from_7_after_deflicker_matches_full_run(rig, tmp_path):
    rig.jumps = {18: 30}
    assert go(rig, tmp_path) == 0
    full = (tmp_path / "out" / "x.mp4").read_bytes()
    (tmp_path / "out" / "x.mp4").unlink()
    assert go(rig, tmp_path, "--from", "7") == 0
    assert rig.result.deflicker_ran
    assert (tmp_path / "out" / "x.mp4").read_bytes() == full


@pytest.mark.parametrize(
    "bad", [["--from", "0"], ["--to", "8"], ["--from", "x"], ["--from", "5", "--to", "2"]]
)
def test_stage_bad_range_exits_2_and_writes_nothing(bad, rig, tmp_path, capsys):
    project = tmp_path / "proj"
    try:
        code = go(rig, tmp_path, *bad)
    except SystemExit as stop:
        code = stop.code
    assert code == 2
    assert not project.exists()
    assert rig.calls == []


def run_json(rig, tmp_path, capsys, *extra):
    capsys.readouterr()
    code = go(rig, tmp_path, "--json", *extra)
    lines = capsys.readouterr().out.splitlines()
    return code, [json.loads(line) for line in lines]


def test_json_events(rig, tmp_path, capsys):
    """WF-AC11: start and done in pairs in step order, the summary last."""
    code, events = run_json(rig, tmp_path, capsys)
    assert code == 0
    pairs = events[:-1]
    assert [e["event"] for e in pairs] == ["start", "done"] * 7
    assert [e["step"] for e in pairs] == [n for n in range(1, 8) for _ in (0, 1)]
    assert [e["name"] for e in pairs[::2]] == list(headless.STEP_NAMES)
    assert all("details" in e for e in pairs[1::2])
    summary = events[-1]
    assert summary["event"] == "summary"
    assert summary["frame_count"] == 30 and summary["clip_range"] == [4, 33]
    assert summary["output"] == str(tmp_path / "out" / "x.mp4")
    assert summary["top_before"]["frame"] >= 4


def test_json_step_failure(rig, tmp_path, capsys):
    """WF-AC11: a failed step gives an error line and exit code 1."""
    rig.fail_render_in = "preview"
    code, events = run_json(rig, tmp_path, capsys)
    assert code == 1
    assert events[-1]["event"] == "error"
    assert (events[-1]["step"], events[-1]["code"]) == (5, "step_failed")
    assert all(e["event"] != "summary" for e in events)


def test_json_refusals(rig, tmp_path, capsys):
    code, events = run_json(rig, tmp_path, capsys, "--from", "3")
    assert code == 2
    assert events == [events[0]] and events[0]["event"] == "error"
    assert (events[0]["step"], events[0]["code"]) == (1, "not_run")
    (tmp_path / "proj").mkdir()
    (tmp_path / "proj" / "lapse.lock").write_text(
        json.dumps({"pid": os.getpid(), "opener": "mcp"}), encoding="utf-8"
    )
    code, events = run_json(rig, tmp_path, capsys)
    assert code == 2
    assert (events[0]["step"], events[0]["code"]) == (None, "locked")
    code, events = run_json(rig, tmp_path, capsys, "--from", "5", "--to", "2")
    assert code == 2 and events[0]["code"] == "bad_args" and events[0]["step"] is None


def test_lock_live_holder_refuses(rig, tmp_path, capsys):
    """WF-AC12: a live holder refuses the run and is named by its process id."""
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    lock_file = tmp_path / "proj" / "lapse.lock"
    lock_file.write_text(json.dumps({"pid": os.getpid(), "opener": "mcp"}), encoding="utf-8")
    before = listing(tmp_path)
    assert go(rig, tmp_path) == 2
    err = capsys.readouterr().err
    assert str(os.getpid()) in err and "mcp" in err
    assert listing(tmp_path) == before


def test_lock_unreadable_refuses_with_the_unknown_holder_text(rig, tmp_path, capsys, monkeypatch):
    (tmp_path / "proj").mkdir()
    lock_file = tmp_path / "proj" / "lapse.lock"
    lock_file.write_text(json.dumps({"pid": os.getpid(), "opener": "mcp"}), encoding="utf-8")
    before = lock_file.read_bytes()
    ticks = iter(range(10**6))
    monkeypatch.setattr(lock, "_now", lambda: next(ticks) * 0.05)
    monkeypatch.setattr(lock, "_sleep", lambda seconds: None)

    def unreadable(path):
        raise PermissionError("busy")

    monkeypatch.setattr(lock, "_read_text", unreadable)
    code, events = run_json(rig, tmp_path, capsys)
    assert code == 2
    assert (events[0]["step"], events[0]["code"]) == (None, "locked")
    assert "该项目的锁文件读不出来，可能正被另一个程序使用" in json.dumps(
        events[0], ensure_ascii=False
    )
    assert lock_file.read_bytes() == before


def test_lock_dead_holder_is_cleared(rig, tmp_path):
    """WF-AC12: the lock of a dead process does not stop the run."""
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    (tmp_path / "proj").mkdir()
    lock_file = tmp_path / "proj" / "lapse.lock"
    lock_file.write_text(json.dumps({"pid": child.pid, "opener": "ui"}), encoding="utf-8")
    assert go(rig, tmp_path) == 0
    assert not lock_file.exists()


def test_lock_is_released_after_a_failure(rig, tmp_path):
    rig.fail_render_in = "preview"
    assert go(rig, tmp_path) == 1
    assert not (tmp_path / "proj" / "lapse.lock").exists()


def test_cancel_in_the_encode_step(rig, tmp_path, capsys, monkeypatch):
    """WF-AC13."""
    real = headless.encode_mp4

    def interrupted(*args, **kwargs):
        signal.raise_signal(signal.SIGINT)
        return real(*args, **kwargs)

    monkeypatch.setattr(headless, "encode_mp4", interrupted)
    handler = signal.getsignal(signal.SIGINT)
    assert go(rig, tmp_path) == 130
    assert signal.getsignal(signal.SIGINT) is handler
    assert list((tmp_path / "out").iterdir()) == []
    proj = tmp_path / "proj"
    assert not (proj / "lapse.lock").exists()
    assert len(list((proj / "render").glob("*.jpg"))) == 30
    assert "已取消" in capsys.readouterr().err
    assert load_project(tmp_path).workflow.status(7) is Status.NOT_DONE


def test_cancel_json_error_line(rig, tmp_path, capsys, monkeypatch):
    real = headless.encode_mp4

    def interrupted(*args, **kwargs):
        signal.raise_signal(signal.SIGINT)
        return real(*args, **kwargs)

    monkeypatch.setattr(headless, "encode_mp4", interrupted)
    code, events = run_json(rig, tmp_path, capsys)
    assert code == 130
    assert (events[-1]["step"], events[-1]["code"]) == (7, "cancelled")


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows console")
@pytest.mark.parametrize("key", ["ctrl_c", "close"])
def test_a_run_stops_at_once_while_photos_render(rig, tmp_path, key):
    """INS-AC7: a real Ctrl+C, and the console window closed: neither waits for the photos still
    to do, and no program is left. The console is hidden. The `render` programs left in 0.23.0 are
    the probe renders of the fixed profile (step 3); the frames are the exports of the next test."""
    folder, hold = tmp_path / "proj", tmp_path / "hold"
    (folder / "pids").mkdir(parents=True)
    hold.touch()
    script = Path(__file__).with_name("console_rig.py")
    child = subprocess.Popen(
        [sys.executable, script, key, rig.footage, folder, hold],
        env=os.environ | {"PYTHONPATH": str(script.parent.parent)},
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        startupinfo=subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW),
    )
    try:
        code = child.wait(60)
        pids = [int(file.stem) for file in (folder / "pids").iterdir()]
        assert pids and not [pid for pid in pids if lock.process_alive(pid)]
    finally:
        child.kill()
        hold.unlink()  # ends what is left after a failure
    assert code == 130 or key == "close"  # Windows ends a program whose console is closed
    assert not (folder / "lapse.lock").exists()
    assert not (folder / "look").exists()  # no half-made profile


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows console")
@pytest.mark.parametrize("key", ["ctrl_c", "close"])
def test_a_run_stops_at_once_while_the_render_libraries_export(rig, tmp_path, key):
    """INS-AC7 on the render route of 0.23.0: the exports of both render libraries are programs
    started through the streaming `guard.run` (`on_line`); a real Ctrl+C, and the console window
    closed: neither waits for them, no program is left and no frame is half made."""
    folder, hold = tmp_path / "proj", tmp_path / "hold"
    (folder / "pids").mkdir(parents=True)
    hold.touch()
    script = Path(__file__).with_name("console_rig.py")
    child = subprocess.Popen(
        [sys.executable, script, f"{key}:export", rig.footage, folder, hold],
        env=os.environ | {"PYTHONPATH": str(script.parent.parent)},
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        startupinfo=subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW),
    )
    try:
        code = child.wait(60)
        pids = [int(file.stem) for file in (folder / "pids").iterdir()]
        assert len(pids) >= 2 and not [pid for pid in pids if lock.process_alive(pid)]
    finally:
        child.kill()
        hold.unlink()  # ends what is left after a failure
    assert code == 130 or key == "close"  # Windows ends a program whose console is closed
    assert not (folder / "lapse.lock").exists()
    assert not list((folder / "preview").glob("*.stamp"))  # nothing counts as rendered


def status_text(capsys, project):
    capsys.readouterr()
    assert entry.main(["status", str(project)]) == 0
    return capsys.readouterr().out


def test_status_states_are_read_only(rig, tmp_path, capsys):
    """WF-AC14: with done and stale steps."""
    proj = tmp_path / "proj"
    assert go(rig, tmp_path, "--to", "3") == 0
    before = listing(tmp_path)
    text = status_text(capsys, proj)
    assert "步骤 3/7 LightCraft 编辑: 已完成" in text and "步骤 4/7 读回并过渡: 未执行" in text
    assert "最近输出: 无" in text
    assert go(rig, tmp_path) == 0
    assert go(rig, tmp_path, "--range", "5,10", "--to", "1") == 0
    before = listing(tmp_path)
    text = status_text(capsys, proj)
    assert "步骤 4/7 读回并过渡: 已过期" in text and "步骤 1/7 打开文件夹: 已完成" in text
    assert "步骤 6/7 视觉去闪: 已过期" in text or "步骤 6/7 视觉去闪: 不需要" in text
    assert "剪辑范围: 5–10" in text
    (proj / "lapse.lock").write_text(
        json.dumps({"pid": os.getpid(), "opener": "ui"}), encoding="utf-8"
    )
    before = listing(tmp_path)
    status_text(capsys, proj)
    assert listing(tmp_path) == before


def test_status_leaves_a_project_with_steps_not_run_alone(rig, tmp_path, capsys):
    """WF-AC14: with steps that have not run."""
    assert go(rig, tmp_path, "--to", "3") == 0
    before = listing(tmp_path / "proj")
    assert "步骤 4/7 读回并过渡: 未执行" in status_text(capsys, tmp_path / "proj")
    assert listing(tmp_path / "proj") == before


def test_status_json_and_not_needed(rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    assert entry.main(["status", str(tmp_path / "proj"), "--json"]) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    data = json.loads(out)
    assert [s["state"] for s in data["steps"]] == ["已完成"] * 5 + ["不需要", "已完成"]
    assert data["clip_range"] == [4, 33]
    assert len(data["keyframes"]) >= 2
    assert data["output"] == str(tmp_path / "out" / "x.mp4")


def test_status_missing_project_exits_2(tmp_path, capsys, rig):
    assert entry.main(["status", str(tmp_path / "none")]) == 2
    assert capsys.readouterr().err
    assert not (tmp_path / "none").exists()


def test_status_never_calls_a_guard_write(rig, tmp_path, monkeypatch, capsys):
    assert go(rig, tmp_path) == 0

    def refuse(*args, **kwargs):
        raise AssertionError("status wrote")

    for name in ("write_text", "write_bytes", "delete", "make_dir", "replace", "move"):
        monkeypatch.setattr(guard, name, refuse)
    assert entry.main(["status", str(tmp_path / "proj")]) == 0


def test_help_lists_the_new_options(capsys):
    with pytest.raises(SystemExit):
        entry.main(["run", "--help"])
    text = capsys.readouterr().out
    for word in ("--from", "--to", "--json"):
        assert word in text
    with pytest.raises(SystemExit) as stop:
        entry.main(["status", "--help"])
    assert stop.value.code == 0


def test_stage_deflicker_off_run_then_from_7_needs_no_luts(rig, tmp_path):
    rig.jumps = {18: 30}
    assert go(rig, tmp_path, "--deflicker", "off") == 0
    off = (tmp_path / "out" / "x.mp4").read_bytes()
    (tmp_path / "out" / "x.mp4").unlink()
    assert load_project(tmp_path).workflow.status(6) is Status.NOT_DONE
    assert go(rig, tmp_path, "--from", "7", "--deflicker", "off") == 0
    assert not rig.result.deflicker_ran
    assert (tmp_path / "out" / "x.mp4").read_bytes() == off
    assert not load_project(tmp_path).export.apply_deflicker


def test_stage_from_7_deflicker_off_ignores_earlier_luts(rig, tmp_path):
    rig.jumps = {18: 30}
    full = tmp_path / "full"
    assert go(rig, tmp_path, "--deflicker", "off", project=full) == 0
    uncorrected = (tmp_path / "out" / "x.mp4").read_bytes()
    assert go(rig, tmp_path, "--deflicker", "on") == 0
    corrected = (tmp_path / "out" / "x.mp4").read_bytes()
    assert corrected != uncorrected
    assert go(rig, tmp_path, "--from", "7", "--deflicker", "off") == 0
    assert not rig.result.deflicker_ran
    assert (tmp_path / "out" / "x.mp4").read_bytes() == uncorrected
    assert not load_project(tmp_path).export.apply_deflicker
    assert load_project(tmp_path).workflow.status(6) is Status.DONE


@pytest.mark.parametrize(
    ("extra", "flag", "step"),
    [
        (["--from", "4", "--range", "10,20"], "--range", 1),
        (["--from", "5", "--level", "50"], "--level", 4),
        (["--to", "6", "--fps", "24"], "--fps", 7),
        (["--to", "6", "--crf", "20"], "--crf", 7),
        (["--to", "3", "--resolution", "4k"], "--resolution", 7),
        (["--to", "6", "--aspect", "1:1"], "--aspect", 7),
        (["--to", "6", "--crop-position", "0"], "--crop-position", 7),
        (["--from", "2", "--to", "3", "--engine", "lightcraft"], "--engine", 7),
    ],
)
def test_stage_option_outside_its_step_is_bad_args(extra, flag, step, rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    before = listing(tmp_path)
    assert go(rig, tmp_path, *extra, "--json") == 2
    event = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert event["code"] == "bad_args" and event["step"] == step
    assert flag in event["message"] and f"步骤 {step}" in event["message"]
    assert listing(tmp_path) == before
    assert not (tmp_path / "proj" / "lapse.lock").exists()


def test_json_argparse_error_is_an_error_line(rig, tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        go(rig, tmp_path, "--from", "9", "--json")
    assert stop.value.code == 2
    event = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert event["event"] == "error" and event["code"] == "bad_args"
    assert not (tmp_path / "proj").exists()


def test_stage_from_7_deflicker_on_without_a_result_is_refused(rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    assert load_project(tmp_path).workflow.status(6) is Status.NOT_NEEDED
    capsys.readouterr()
    before = listing(tmp_path)
    assert go(rig, tmp_path, "--from", "7", "--deflicker", "on", "--json") == 2
    event = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert event["code"] == "bad_args" and event["step"] == 6
    assert "--from 6 --deflicker on" in event["message"]
    assert listing(tmp_path) == before
    assert not (tmp_path / "proj" / "lapse.lock").exists()


def test_stage_deflicker_outside_steps_6_and_7_is_refused(rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    before = listing(tmp_path)
    assert go(rig, tmp_path, "--to", "5", "--deflicker", "off", "--json") == 2
    event = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert event["code"] == "bad_args" and "--deflicker" in event["message"]
    assert listing(tmp_path) == before
    assert not (tmp_path / "proj" / "lapse.lock").exists()


def test_stage_from_6_then_from_7_deflicker_on_exports_corrected_frames(rig, tmp_path):
    rig.jumps = {18: 30}
    assert go(rig, tmp_path, "--to", "5") == 0
    assert go(rig, tmp_path, "--from", "6", "--to", "6", "--deflicker", "on") == 0
    assert load_project(tmp_path).workflow.status(6) is Status.DONE
    assert go(rig, tmp_path, "--from", "7", "--deflicker", "on") == 0
    assert rig.result.deflicker_ran
    staged = (tmp_path / "out" / "x.mp4").read_bytes()
    full = tmp_path / "full"
    assert go(rig, tmp_path, "--deflicker", "on", project=full) == 0
    assert (tmp_path / "out" / "x.mp4").read_bytes() == staged


def _curve_keyframes(rig, tmp_path):
    """Three in-range keyframes (positions 4, 15, 33) of a project made by a first run."""
    assert go(rig, tmp_path, "--level", "0") == 0
    project = load_project(tmp_path)
    project.keyframes = {}
    keys = []
    for index, exposure, temp in ((4, 0.0, 3000.0), (15, 1.0, 4000.0), (33, 1.0, 6000.0)):
        params = copy.deepcopy(BASE)
        params["light"]["exposure"] = exposure
        params["wb"]["temp"] = temp
        project.keyframes[f"DSC{index:04d}.ARW"] = params
        keys.append((index, params))
    headless.save(tmp_path / "proj", project)
    return keys


def _settings(tmp_path, index):
    path = tmp_path / "proj" / "settings" / f"DSC{index:04d}.json"
    return json.loads(path.read_text("utf-8"))


def test_curve_option_writes_smooth_frames_and_is_kept(rig, tmp_path):
    from lapse.core.transition import interpolate

    keys = _curve_keyframes(rig, tmp_path)
    assert load_project(tmp_path).curve == "linear"
    assert go(rig, tmp_path, "--level", "0", "--curve", "smooth") == 0
    assert load_project(tmp_path).curve == "smooth"
    smooth = {i: _settings(tmp_path, i) for i in range(4, 34)}
    for i, params in smooth.items():
        want = interpolate(keys, i, "smooth")
        assert params["light"]["exposure"] == pytest.approx(want["light"]["exposure"])
        assert params["wb"]["temp"] == pytest.approx(want["wb"]["temp"])
    assert any(
        smooth[i]["wb"]["temp"] != pytest.approx(interpolate(keys, i)["wb"]["temp"])
        for i in range(5, 33)
    )
    assert go(rig, tmp_path, "--level", "0") == 0
    assert load_project(tmp_path).curve == "smooth"
    assert {i: _settings(tmp_path, i) for i in range(4, 34)} == smooth
    assert go(rig, tmp_path, "--level", "0", "--curve", "linear") == 0
    assert load_project(tmp_path).curve == "linear"
    assert _settings(tmp_path, 10)["wb"]["temp"] == pytest.approx(
        interpolate(keys, 10)["wb"]["temp"]
    )


def test_curve_option_is_refused_outside_step_4(rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "5", "--curve", "smooth", "--json") == 2
    event = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert event["code"] == "bad_args" and event["step"] == 4 and "--curve" in event["message"]


def test_curve_option_rejects_unknown_value(rig, tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        go(rig, tmp_path, "--curve", "foo")
    assert stop.value.code == 2
    assert "--curve" in capsys.readouterr().err


def _review_module():
    import importlib.util

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("review", root / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    return review


def _recipe_rig(rig, tmp_path, monkeypatch, stored):
    """A graded project stored with curve `stored`, steps 1 to 6 done; the recipe's runs go
    through the stand-ins, and the `fail_on`-th one (1 or 2) raises the given error."""
    _curve_keyframes(rig, tmp_path)
    assert go(rig, tmp_path, "--level", "0", "--curve", stored, "--deflicker", "on") == 0
    review = _review_module()
    monkeypatch.setattr(review.tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", str(rig.footage))
    real = headless.run_headless
    runs = []

    def staged(options, **kwargs):
        runs.append(options.curve)
        result = real(
            options,
            reader=rig.reader,
            decoder=rig.decoder,
            runner=rig,
            **kwargs,
        )
        return result

    monkeypatch.setattr(headless, "run_headless", staged)
    return review, runs


def _stale_after(tmp_path):
    from lapse.project import open_project

    project = open_project(tmp_path / "proj").project
    return project, {s for s in range(4, 7) if project.workflow.is_stale(s)}


def _frames_curve(tmp_path):
    """The curve the project's files were built from: which one `settings/` matches."""
    from lapse.core.transition import interpolate

    project = load_project(tmp_path)
    keys = [(int(k[3:7]), p) for k, p in project.keyframes.items()]
    probe = _settings(tmp_path, 10)["wb"]["temp"]
    for curve in ("linear", "smooth"):
        if probe == pytest.approx(interpolate(keys, 10, curve)["wb"]["temp"]):
            return curve


@pytest.mark.parametrize("stored", ["linear", "smooth"])
def test_tr_ac13_leaves_the_project_matching_its_files(rig, tmp_path, monkeypatch, stored):
    review, runs = _recipe_rig(rig, tmp_path, monkeypatch, stored)
    other = "smooth" if stored == "linear" else "linear"
    review.tr_ac13(project=tmp_path / "proj")
    assert runs == [other, stored]
    project, stale = _stale_after(tmp_path)
    assert project.curve == stored
    assert _frames_curve(tmp_path) == stored
    assert project.workflow.inputs[Change.CURVE] == stored
    assert not project.workflow.stale_causes(4) and not project.workflow.stale_causes(5)
    assert project.workflow.is_stale(6)


@pytest.mark.parametrize("stored", ["linear", "smooth"])
def test_tr_ac13_cancel_before_the_stored_curve_marks_steps_stale(
    rig, tmp_path, monkeypatch, stored
):
    review, runs = _recipe_rig(rig, tmp_path, monkeypatch, stored)
    real = headless.run_headless

    def cancelled(options, **kwargs):
        if runs:
            raise headless.RunCancelledError(5, "视觉预览")
        runs.append(options.curve)
        return real(options, **kwargs)

    monkeypatch.setattr(headless, "run_headless", cancelled)
    with pytest.raises(headless.RunCancelledError):
        review.tr_ac13(project=tmp_path / "proj")
    project, stale = _stale_after(tmp_path)
    assert project.curve == stored
    assert project.workflow.inputs[Change.CURVE] == stored
    assert stale == {4, 6} and project.workflow.status(5) != Status.DONE


@pytest.mark.parametrize("stored", ["linear", "smooth"])
def test_tr_ac13_failure_in_the_second_run_marks_steps_stale(rig, tmp_path, monkeypatch, stored):
    review, runs = _recipe_rig(rig, tmp_path, monkeypatch, stored)
    real = headless.run_headless

    def failing(options, **kwargs):
        if len(runs) == 1:
            rig.fail_render_in = "preview"
        return real(options, **kwargs)

    monkeypatch.setattr(headless, "run_headless", failing)
    with pytest.raises(headless.StepFailed):
        review.tr_ac13(project=tmp_path / "proj")
    rig.fail_render_in = None
    project, stale = _stale_after(tmp_path)
    assert project.curve == stored
    assert project.workflow.inputs[Change.CURVE] == stored
    assert project.workflow.status(5) != Status.DONE
    assert project.workflow.is_stale(6)


def _graded_render(rig):
    """A render stand-in whose brightness follows the frame's white balance setting."""
    real = rig.render_libraries.make_image

    def make_image(out, file_name, long_edge, quality):
        real(out, file_name, long_edge, quality)
        settings = out.parent.parent / "settings" / f"{Path(file_name).stem}.json"
        temp = json.loads(settings.read_text("utf-8"))["wb"]["temp"]
        Image.fromarray(np.full((64, 96, 3), int(temp / 30), np.uint8), "RGB").save(out)

    rig.render_libraries.make_image = make_image


@pytest.mark.parametrize("exported", [True, False])
def test_tr_ac13_compares_the_preview_frames_each_run_rendered(
    rig, tmp_path, monkeypatch, exported
):
    import shutil

    import lapse.export

    review, runs = _recipe_rig(rig, tmp_path, monkeypatch, "linear")
    if not exported:
        shutil.rmtree(tmp_path / "proj" / "render")
    _graded_render(rig)
    before = len(rig.calls_of("render"))
    seen = {}

    def encode(versions, **kwargs):
        for name, frames in versions:
            seen[name] = {p.name: p.read_bytes() for p in frames}
        return {}

    monkeypatch.setattr(lapse.export, "encode_comparison", encode)
    review.tr_ac13(project=tmp_path / "proj")
    targets = {
        Path(a[a.index("-o") + 1]).name.replace(".part", "")
        for a in rig.calls_of("render")[before:]
        if Path(a[a.index("-o") + 1]).parent.name == "preview"
    }
    folders = {Path(a[a.index("-o") + 1]).parent.name for a in rig.calls_of("render")[before:]}
    assert folders == {"preview"}
    assert len(rig.calls_of("render")[before:]) == 2 * len(targets)
    assert set(seen["直线"]) == set(seen["平滑"]) == targets
    assert any(seen["直线"][n] != seen["平滑"][n] for n in targets)


def test_exp_ac6_recipe_exports_4k_and_prints_the_time_and_the_size(
    rig, tmp_path, monkeypatch, capsys
):
    """FT-AC2: the EXP-AC6 recipe on synthetic frames, with the EXP-AC1 format check."""
    from test_export import _ffprobe

    review = _review_module()
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(review.tempfile, "tempdir", str(tmp_path / "tmp"))
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", str(rig.footage))
    real = headless.run_headless
    monkeypatch.setattr(
        headless,
        "run_headless",
        lambda options, **kw: real(
            options, reader=rig.reader, decoder=rig.decoder, runner=rig, **kw
        ),
    )
    stream = _ffprobe(review.RECIPES["EXP-AC6"]())
    assert (stream["codec_name"], stream["pix_fmt"]) == ("h264", "yuv420p")
    assert stream["bits_per_raw_sample"] == "8"
    assert {stream[f"color_{k}"] for k in ("space", "primaries", "transfer")} == {"bt709"}
    assert stream["nb_read_frames"] == "30"
    assert (stream["width"], stream["height"]) == (3840, 2160)
    out = capsys.readouterr().out
    assert re.search(r"render time of step 7: \d+ s", out)
    assert re.search(r"size of render/: \d+\.\d+ GB", out)


@pytest.mark.xfail(strict=True, reason="no FT-AC1 recipe and no plan-only mode in tools/review.py")
def test_ft_ac1_recipe_is_registered():
    """FT-AC2: the full films of the three sequences (FT-AC1)."""
    assert "FT-AC1" in _review_module().RECIPES


# SEQ-R9 reference region (SEQ-AC17 CLI, SEQ-AC19 recipe)


def _two_tone(rig):
    """A decoder whose top half is bright and bottom half dark, and the file names it decoded."""
    rig.decodes = []

    def decoder(path):
        rig.decodes.append(Path(path).name)
        index = int(Path(path).stem[3:])
        lin = np.full((96, 128, 3), 0.02 + 0.001 * (index % 3), np.float32)
        lin[:48] = 0.3 + 0.01 * (index % 5)
        return lin, [2.0, 1.0, 1.5, 1.0]

    rig.decoder = decoder


def _frames_lum(tmp_path):
    import csv

    with (tmp_path / "proj" / "frames.csv").open(encoding="utf-8", newline="") as f:
        return [float(row["lum"]) for row in csv.DictReader(f)]


def test_region_option_is_stored_kept_cleared_and_changes_lum(rig, tmp_path):
    _two_tone(rig)
    assert go(rig, tmp_path, "--to", "4") == 0
    original = _frames_lum(tmp_path)
    assert load_project(tmp_path).region is None and len(rig.decodes) == FOLDER_FRAMES
    assert go(rig, tmp_path, "--to", "4", "--region", "0.01,0.0,1.0,0.5") == 0
    project = load_project(tmp_path)
    assert project.region == (0.0, 0.0, 1.0, 0.5)
    top = _frames_lum(tmp_path)
    assert all(a > b + 1 for a, b in zip(top, original, strict=True))
    assert project.workflow.inputs[Change.REGION] == (0.0, 0.0, 1.0, 0.5)
    assert go(rig, tmp_path, "--to", "4") == 0
    assert load_project(tmp_path).region == (0.0, 0.0, 1.0, 0.5)
    assert _frames_lum(tmp_path) == top
    assert go(rig, tmp_path, "--to", "4", "--region", "none") == 0
    assert load_project(tmp_path).region is None
    assert _frames_lum(tmp_path) == original
    assert len(rig.decodes) == FOLDER_FRAMES


def test_region_change_makes_steps_4_to_6_stale(rig, tmp_path):
    assert go(rig, tmp_path, "--deflicker", "on") == 0
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,1,0.5") == 0
    workflow = load_project(tmp_path).workflow
    assert workflow.status(5) is Status.DONE and workflow.stale_causes(5) == [Change.REGION]
    assert go(rig, tmp_path, "--from", "4", "--to", "4", "--region", "none") == 0
    assert not load_project(tmp_path).workflow.stale_causes(5)
    assert go(rig, tmp_path, "--from", "4", "--to", "4", "--region", "0,0,1,0.5") == 0
    assert load_project(tmp_path).workflow.stale_causes(5) == [Change.REGION]
    # a run from step 1 over a stale project rebuilds step 5 and 6 with the region lum
    assert go(rig, tmp_path, "--region", "0,0,1,0.5", "--deflicker", "on") == 0
    assert not load_project(tmp_path).workflow.stale_steps()


@pytest.mark.parametrize("value", ["0.1,0.2,0.3", "0,0,1.5,1", "a,b,c,d", "1,1,0,0"])
def test_region_option_rejects_bad_values_and_writes_nothing(rig, tmp_path, capsys, value):
    with pytest.raises(SystemExit) as stop:
        go(rig, tmp_path, "--region", value)
    assert stop.value.code == 2
    assert "--region" in capsys.readouterr().err
    assert not (tmp_path / "proj").exists()


def test_region_option_checks_the_cell_count_only_after_the_orientation_is_known():
    from lapse.__main__ import _region
    from lapse.core.meter import align_region

    box = "0,0.02,1,0.07"  # one cell high in a 32-row grid, two in a 48-row grid
    assert _region(box) == (0.0, 0.02, 1.0, 0.07)
    with pytest.raises(ValueError):
        align_region((0.0, 0.02, 1.0, 0.07), 32, 48)
    assert align_region((0.0, 0.02, 1.0, 0.07), 48, 32)[3] == 3 / 48


def test_too_small_region_on_an_existing_project_is_refused_and_changes_nothing(
    rig, tmp_path, capsys
):
    _two_tone(rig)
    assert go(rig, tmp_path, "--to", "4") == 0
    before = listing(tmp_path / "proj")
    capsys.readouterr()
    touched = []
    rig.reader = rig.decoder = lambda path: touched.append(path)
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,0.01,0.01") == 2
    seen = capsys.readouterr()
    assert "不足 2 x 2 个格子" in seen.err
    for text in (seen.err, seen.out):
        assert "步骤 1 失败" not in text and "步骤 1/7" not in text
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,0.01,0.01", "--json") == 2
    lines = capsys.readouterr().out.strip().splitlines()
    event = json.loads(lines[-1])
    assert event["event"] == "error" and event["code"] == "bad_args" and event["step"] == 4
    assert "不足 2 x 2 个格子" in event["message"]
    assert not any('"start"' in line for line in lines)
    assert listing(tmp_path / "proj") == before
    assert load_project(tmp_path).region is None
    assert touched == []


def test_too_small_region_on_a_fresh_project_is_a_bad_argument(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,0.01,0.01") == 2
    seen = capsys.readouterr()
    assert "不足 2 x 2 个格子" in seen.err
    assert "步骤 1 失败" not in seen.err + seen.out and "打开文件夹: " not in seen.err
    other = tmp_path / "other"
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,0.01,0.01", "--json", project=other) == 2
    event = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert event["code"] == "bad_args" and event["step"] == 4
    assert "不足 2 x 2 个格子" in event["message"]
    assert "打开文件夹" not in event["message"] and "步骤 1 失败" not in event["message"]
    for name in ("proj", "other"):
        if (tmp_path / name / "project.json").exists():
            assert load_project(tmp_path, name).region is None


def test_run_headless_raises_bad_args_for_a_too_small_region(rig, tmp_path):
    options = headless.RunOptions(
        footage=rig.footage,
        project=tmp_path / "proj",
        output=tmp_path / "out" / "x.mp4",
        to_step=4,
        region=(0.0, 0.0, 0.01, 0.01),
    )
    guard.init([rig.footage])
    with pytest.raises(headless.BadArgs) as raised:
        headless.run_headless(options, reader=rig.reader, decoder=rig.decoder, runner=rig)
    assert "不足 2 x 2 个格子" in str(raised.value)


def test_mcp_work_reports_bad_args_without_a_step_label(tmp_path, monkeypatch):
    from lapse import mcp_server

    def refuse(options, **kwargs):
        raise headless.BadArgs(4, "参考区域太小,不足 2 x 2 个格子")

    monkeypatch.setattr(mcp_server, "run_headless", refuse)
    monkeypatch.setattr(mcp_server, "release", lambda project: None)
    options = headless.RunOptions(footage=tmp_path, project=tmp_path, output=tmp_path / "x.mp4")
    state, active = mcp_server._State(), mcp_server._Active(project=tmp_path)
    state.active = active
    mcp_server._work(state, active, options, (None, None, None), (None, None, None))
    assert state.last["state"] == "failed"
    assert state.last["message"] == "参考区域太小,不足 2 x 2 个格子"


def test_region_two_rows_high_is_accepted_on_portrait_footage_only(rig, tmp_path, capsys):
    box = "0,0.02,1,0.07"  # 2 rows of a 48-row portrait grid, 1 row of a 32-row landscape grid

    def shape(height, width):
        def decoder(path):
            return np.full((height, width, 3), 0.2, np.float32), [2.0, 1.0, 1.5, 1.0]

        rig.decoder = decoder

    shape(96, 128)
    assert go(rig, tmp_path, "--to", "4") == 0
    saved = (tmp_path / "proj" / "project.json").read_bytes()
    capsys.readouterr()
    assert go(rig, tmp_path, "--to", "4", "--region", box) == 2
    assert "不足 2 x 2 个格子" in capsys.readouterr().err
    assert (tmp_path / "proj" / "project.json").read_bytes() == saved

    portrait = tmp_path / "portrait"
    portrait.mkdir()
    shape(128, 96)
    assert go(rig, portrait, "--to", "4", "--region", box) == 0
    assert load_project(portrait).region == (0.0, 1 / 48, 1.0, 3 / 48)


def test_region_option_is_refused_outside_step_4(rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "5", "--region", "0,0,1,0.5", "--json") == 2
    event = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert event["code"] == "bad_args" and event["step"] == 4 and "--region" in event["message"]


def test_region_status_line_is_shown_only_with_a_region(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--to", "4") == 0
    assert "参考区域" not in capsys.readouterr().out
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,1,0.5") == 0
    assert "参考区域: 0,0,1,0.5" in capsys.readouterr().out


def _old_project(rig, tmp_path):
    """A project metered before the grid existed: cache and browse images, no grid file."""
    _two_tone(rig)
    assert go(rig, tmp_path, "--to", "4") == 0
    guard.reset()
    (tmp_path / "proj" / "cache" / "meter_grid.npy").unlink()
    rig.decodes.clear()


def test_region_on_an_old_project_needs_remeter_and_changes_nothing(rig, tmp_path, capsys):
    _old_project(rig, tmp_path)
    saved = (tmp_path / "proj" / "project.json").read_bytes()
    capsys.readouterr()
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,1,0.5") == 1
    err = capsys.readouterr().err
    assert "需要先重新测光" in err and "--remeter" in err
    assert (tmp_path / "proj" / "project.json").read_bytes() == saved
    assert rig.decodes == [] and not (tmp_path / "proj" / "cache" / "meter_grid.npy").exists()
    # the same without a region decodes nothing and still works (reopening never decodes)
    assert go(rig, tmp_path, "--to", "4") == 0 and rig.decodes == []


def test_stored_region_without_a_grid_fails_and_never_uses_whole_frame_lum(rig, tmp_path, capsys):
    _two_tone(rig)
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,1,0.5") == 0
    guard.reset()
    (tmp_path / "proj" / "cache" / "meter_grid.npy").unlink()
    capsys.readouterr()
    top = _frames_lum(tmp_path)
    assert go(rig, tmp_path, "--to", "4") == 1
    assert "需要先重新测光" in capsys.readouterr().err
    assert _frames_lum(tmp_path) == top


def test_remeter_decodes_each_frame_once_then_nothing(rig, tmp_path):
    _old_project(rig, tmp_path)
    original = _frames_lum(tmp_path)
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,1,0.5", "--remeter") == 0
    assert sorted(rig.decodes) == [f"DSC{i:04d}.ARW" for i in range(FOLDER_FRAMES)]
    assert load_project(tmp_path).region == (0.0, 0.0, 1.0, 0.5)
    rig.decodes.clear()
    assert go(rig, tmp_path, "--to", "4", "--remeter") == 0
    assert go(rig, tmp_path, "--to", "4", "--region", "none") == 0
    assert rig.decodes == [] and _frames_lum(tmp_path) == original


def _region_recipe_rig(rig, tmp_path, monkeypatch, stored, level="100"):
    """A project with steps 1 to 6 done and region `stored`; the recipe's runs go through the
    stand-ins and `runs` collects each run's region option."""
    _two_tone(rig)
    extra = () if stored is None else ("--region", ",".join(str(v) for v in stored))
    assert go(rig, tmp_path, "--level", level, "--deflicker", "on", *extra) == 0
    review = _review_module()
    monkeypatch.setattr(review.tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", str(rig.footage))
    real = headless.run_headless
    runs = []

    def staged(options, **kwargs):
        runs.append(options)
        return real(options, reader=rig.reader, decoder=rig.decoder, runner=rig, **kwargs)

    monkeypatch.setattr(headless, "run_headless", staged)
    return review, runs


SKY = (0.25, 0.0, 0.75, 0.5)


@pytest.mark.parametrize("stored", [None, SKY])
def test_seq_ac19_leaves_the_project_matching_its_files(rig, tmp_path, monkeypatch, capsys, stored):
    review, runs = _region_recipe_rig(rig, tmp_path, monkeypatch, stored)
    capsys.readouterr()
    review.seq_ac19(project=tmp_path / "proj", region=SKY)
    expected = ["none", SKY] if stored is not None else [SKY, "none"]
    assert [r.region for r in runs] == expected
    assert all(r.level is None and r.remeter and (r.from_step, r.to_step) == (4, 5) for r in runs)
    project, stale = _stale_after(tmp_path)
    assert project.region == stored and project.level.enabled
    assert project.workflow.inputs[Change.REGION] == stored
    assert not project.workflow.stale_causes(4) and not project.workflow.stale_causes(5)
    assert project.workflow.is_stale(6)
    out = capsys.readouterr().out
    assert "SEQ-AC19 整帧: level 修正" in out and "SEQ-AC19 参考区域: level 修正" in out
    assert "1040: 不在范围内" in out


def test_seq_ac19_turns_level_on_and_puts_the_stored_level_back(rig, tmp_path, monkeypatch):
    review, runs = _region_recipe_rig(rig, tmp_path, monkeypatch, None, level="0")
    review.seq_ac19(project=tmp_path / "proj", region=SKY)
    assert all(r.level == 100 for r in runs)
    project, stale = _stale_after(tmp_path)
    assert project.level.enabled is False and project.workflow.inputs[Change.LEVEL] == (False, 0.0)
    assert project.workflow.stale_causes(4) == [Change.LEVEL]  # the files were built with level on


def test_seq_ac19_stored_region_other_than_the_sky_box_is_put_back(rig, tmp_path, monkeypatch):
    review, runs = _region_recipe_rig(rig, tmp_path, monkeypatch, (0.0, 0.5, 1.0, 1.0))
    review.seq_ac19(project=tmp_path / "proj", region=SKY)
    project, stale = _stale_after(tmp_path)
    assert project.region == (0.0, 0.5, 1.0, 1.0)
    assert project.workflow.inputs[Change.REGION] == (0.0, 0.5, 1.0, 1.0)
    assert {4, 5} <= stale


@pytest.mark.parametrize("stored", [None, SKY])
def test_seq_ac19_cancel_or_failure_puts_step_5_back(rig, tmp_path, monkeypatch, stored):
    review, runs = _region_recipe_rig(rig, tmp_path, monkeypatch, stored)
    real = headless.run_headless

    def cancelled(options, **kwargs):
        if runs:
            raise headless.RunCancelledError(5, "视觉预览")
        runs.append(options)
        return real(options, **kwargs)

    monkeypatch.setattr(headless, "run_headless", cancelled)
    with pytest.raises(headless.RunCancelledError):
        review.seq_ac19(project=tmp_path / "proj", region=SKY)
    project, stale = _stale_after(tmp_path)
    assert project.region == stored and project.workflow.inputs[Change.REGION] == stored
    assert project.workflow.status(5) != Status.DONE and 4 in stale and 6 in stale


def test_seq_ac19_compares_the_preview_frames_each_run_rendered(rig, tmp_path, monkeypatch):
    import lapse.export

    review, runs = _region_recipe_rig(rig, tmp_path, monkeypatch, None)
    before = len(rig.calls_of("render"))
    seen = {}

    def encode(versions, **kwargs):
        for name, frames in versions:
            seen[name] = {p.name for p in frames}
        return {}

    monkeypatch.setattr(lapse.export, "encode_comparison", encode)
    review.seq_ac19(project=tmp_path / "proj", region=SKY)
    renders = rig.calls_of("render")[before:]
    targets = {Path(a[a.index("-o") + 1]).name.replace(".part", "") for a in renders}
    assert {Path(a[a.index("-o") + 1]).parent.name for a in renders} == {"preview"}
    assert len(renders) == 2 * len(targets)
    assert set(seen) == {"整帧", "参考区域"} and seen["整帧"] == seen["参考区域"] == targets


def test_seq_ac19_needs_its_inputs(tmp_path, monkeypatch):
    review = _review_module()
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.delenv("LAPSE_FOOTAGE_FUJI_SUNSET", raising=False)
    with pytest.raises(SystemExit, match="LAPSE_FOOTAGE_FUJI_SUNSET"):
        review.seq_ac19(project=tmp_path)
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", str(tmp_path))
    with pytest.raises(SystemExit, match="--project"):
        review.seq_ac19()
    with pytest.raises(SystemExit, match="project.json"):
        review.seq_ac19(project=tmp_path)
    assert "SEQ-AC19" in review.RECIPES
    assert review.main(["TR-AC7", "--region", "0,0,1,1"]) == 2


def test_status_states_the_region_only_when_one_is_stored(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--to", "4") == 0
    capsys.readouterr()
    assert entry.main(["status", str(tmp_path / "proj"), "--json"]) == 0
    assert "region" not in json.loads(capsys.readouterr().out)
    assert go(rig, tmp_path, "--to", "4", "--region", "0,0,1,0.5") == 0
    capsys.readouterr()
    assert entry.main(["status", str(tmp_path / "proj")]) == 0
    assert "参考区域: 0,0,1,0.5" in capsys.readouterr().out
    assert entry.main(["status", str(tmp_path / "proj"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["region"] == [0.0, 0.0, 1.0, 0.5]


def stale_steps(tmp_path):
    workflow = load_project(tmp_path).workflow
    return {s: (workflow.status(s), workflow.is_stale(s)) for s in range(1, 8)}


def test_read_back_reports_the_changed_parameters(rig, tmp_path, capsys):
    """LC-AC13: a differing read-back makes steps 4, 5, 6 and 7 stale and names what changed."""
    assert go(rig, tmp_path, "--deflicker", "on") == 0
    assert load_project(tmp_path).workflow.status(6) is Status.DONE
    name = sorted(load_project(tmp_path).keyframes)[0]
    graded = copy.deepcopy(BASE)
    graded["light"]["exposure"] = 1.5
    graded["wb"]["temp"] = 5200
    rig.catalog = {name: 11}
    rig.gradings = {11: graded}
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 0
    assert rig.result.grade_changes == [GradeChange(name, ("light.exposure", "wb.temp"))]
    line = next(x for x in capsys.readouterr().out.splitlines() if "步骤 3/7" in x and "完成" in x)
    assert Path(name).stem in line and "曝光" in line and "色温" in line
    states = stale_steps(tmp_path)
    assert all(states[s][1] for s in (4, 5, 6, 7))
    assert not any(states[s][1] for s in (1, 2, 3))
    assert Change.LC_GRADES in load_project(tmp_path).workflow.stale_causes(6)


def test_read_back_without_change_changes_nothing(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--deflicker", "on") == 0
    assert load_project(tmp_path).workflow.status(6) is Status.DONE
    names = sorted(load_project(tmp_path).keyframes)
    rig.catalog = {name: 11 + i for i, name in enumerate(names)}
    rig.gradings = {id: copy.deepcopy(BASE) for id in rig.catalog.values()}
    before = load_project(tmp_path).workflow
    states, grades = stale_steps(tmp_path), copy.deepcopy(before.inputs[Change.LC_GRADES])
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 0
    assert rig.result.grade_changes == []
    assert "读回后有变化 0 个" in capsys.readouterr().out
    assert stale_steps(tmp_path) == states
    assert load_project(tmp_path).workflow.inputs[Change.LC_GRADES] == grades


def test_run_marks_the_range_chosen_only_when_it_sets_it(rig, tmp_path):
    assert go(rig, tmp_path, "--to", "1") == 0
    first = load_project(tmp_path)
    assert first.clip_range == SUGGESTED and first.range_chosen is True
    stored = tmp_path / "proj" / "project.json"
    data = json.loads(stored.read_text(encoding="utf-8"))
    data["clip_range"], data["range_chosen"] = [0, FOLDER_FRAMES - 1], False  # the UI's state
    stored.write_text(json.dumps(data), encoding="utf-8")
    assert go(rig, tmp_path, "--to", "1") == 0
    kept = load_project(tmp_path)
    assert kept.clip_range == (0, FOLDER_FRAMES - 1) and kept.range_chosen is False
    assert go(rig, tmp_path, "--to", "1", "--range", "5,20") == 0
    given = load_project(tmp_path)
    assert given.clip_range == (5, 20) and given.range_chosen is True


def test_seq_ac27_a_photo_without_a_time_is_told_after_step_1(rig, tmp_path, capsys):
    """SEQ-R1: only the photos without a time are counted, not every one that lacks EXIF data."""
    assert go(rig, tmp_path, "--to", "2") == 0
    assert "拍摄时间" not in capsys.readouterr().out
    code, events = run_json(rig, tmp_path, capsys, "--to", "2")
    assert code == 0
    for event in (events[1], events[-1]):  # the end of step 1 and the summary
        assert (event["sort_basis"], event["missing_metadata"]) == ("capture_time", 0)

    lost, plain = {3: "EXIF DateTimeOriginal", 5: "EXIF FNumber"}, rig.reader

    def reader(path):
        missing = lost.get(int(path.stem[3:]))
        return {key: value for key, value in plain(path).items() if key != missing}

    rig.reader = reader
    capsys.readouterr()
    assert go(rig, tmp_path, "--to", "2") == 0
    lines = capsys.readouterr().out.splitlines()
    told = lines.index("有 1 张照片没有拍摄时间，因此全部按文件名排序，请检查顺序。")
    assert lines[told - 1].startswith("步骤 1/7") and lines[told + 1].startswith("步骤 2/7")
    code, events = run_json(rig, tmp_path, capsys, "--to", "2")
    assert code == 0
    for event in (events[1], events[-1]):
        assert (event["sort_basis"], event["missing_metadata"]) == ("filename", 2)


def test_seq_r1_damaged_photos_are_named_after_step_1_and_with_the_film(rig, tmp_path, capsys):
    """SEQ-AC28: a cut photo LibRaw would still open, and one that does not decode. The run goes on;
    the one outside the clip range (4 to 33) is not in the film, so the summary leaves it out."""
    from tests.test_frames import tiny_arw  # `mcp_rig` imports this module without the repo root

    cut, kept, plain = rig.footage / "DSC0010.ARW", b"raw 10", rig.decoder

    def decoder(path):
        assert path != cut  # its brightness would be wrong
        if path.stem == "DSC0001":
            raise ValueError("no picture data")
        return plain(path)

    rig.decoder = decoder
    cut.write_bytes(tiny_arw()[:-20])
    assert go(rig, tmp_path) == 0
    lines = capsys.readouterr().out.splitlines()
    told = next(i for i, line in enumerate(lines) if line.startswith("有 2 张照片不完整"))
    assert lines[told - 1].startswith("步骤 1/7") and lines[told + 1].startswith("步骤 2/7")
    assert "第 1 帧 DSC0001.ARW、第 10 帧 DSC0010.ARW" in lines[told]
    [last] = [line for line in lines[lines.index("摘要") :] if "不完整" in line]
    assert last.startswith("有 1 张照片不完整") and "第 10 帧 DSC0010.ARW" in last
    code, events = run_json(rig, tmp_path, capsys, "--from", "7", "--deflicker", "off")
    assert code == 0
    both = [{"frame": 1, "file": "DSC0001.ARW"}, {"frame": 10, "file": "DSC0010.ARW"}]
    assert events[-1]["damaged_photos"] == both
    cut.write_bytes(kept)
    rig.decoder = plain
    code, events = run_json(rig, tmp_path, capsys, "--to", "1")
    assert code == 0 and events[1]["damaged_photos"] == events[-1]["damaged_photos"] == []
    assert go(rig, tmp_path, "--to", "1") == 0
    assert "不完整" not in capsys.readouterr().out


def test_tr_r7_photos_without_an_aperture_or_any_exposure_reach_the_levelling(
    rig, tmp_path, capsys
):
    """TR-AC18: a lens without contacts, then photos that say nothing about the exposure."""
    plain = rig.reader
    for gone in (("EXIF FNumber",), ("EXIF FNumber", "EXIF ExposureTime", "EXIF ISOSpeedRatings")):
        rig.reader = lambda path, gone=gone: {
            key: value for key, value in plain(path).items() if key not in gone
        }
        assert go(rig, tmp_path, "--to", "4", project=tmp_path / f"p{len(gone)}") == 0
        assert "剪辑范围: 4–33" in capsys.readouterr().out  # the gaps are still found


def test_lc_ac43_the_ignored_xmp_are_told_once_after_step_3(rig, tmp_path, capsys):
    line = "素材文件夹里有 2 个 XMP，已忽略。"
    assert go(rig, tmp_path, "--to", "3") == 0
    assert "XMP" not in capsys.readouterr().out
    beside = [rig.footage / "DSC0001.xmp", rig.footage / "DSC0002.XMP"]
    for file in beside:
        file.write_text("x")
    rig.fail_render_in = "preview"  # a later failure does not make it said again
    assert go(rig, tmp_path) == 1
    lines = capsys.readouterr().out.splitlines()
    assert sum(text.startswith(line) for text in lines) == 1
    told = next(i for i, text in enumerate(lines) if text.startswith(line))
    assert lines[told - 1].startswith("步骤 3/7") and lines[told + 1].startswith("步骤 4/7")
    assert load_project(tmp_path).xmp_told  # what the window's step 3 reads (and writes)
    code, events = run_json(rig, tmp_path, capsys, "--to", "3")
    assert code == 0 and events[-1]["xmp_ignored"] == 0
    code, events = run_json(rig, tmp_path, capsys, "--to", "3", "--project", str(tmp_path / "new"))
    assert code == 0 and events[-1]["xmp_ignored"] == 2
    for file in beside:
        file.unlink()


@pytest.mark.parametrize("first", ["1", "2"])
def test_prj_ac16_moved_photos_are_relocated_only_when_they_are_the_same(
    rig, tmp_path, capsys, first
):
    steps = ("--from", first, "--to", "2")
    assert go(rig, tmp_path, "--to", "2", "--range", "5,20") == 0
    project, kept = load_project(tmp_path), listing(tmp_path / "proj")
    old, moved, other = rig.footage, tmp_path / "moved", tmp_path / "other"
    old.rename(moved)
    capsys.readouterr()
    assert go(rig, tmp_path, *steps) == 2  # the recorded folder is gone
    error = capsys.readouterr().err
    assert str(old) in error and "--relocate" in error
    rig.footage = moved
    assert go(rig, tmp_path, *steps) == 1  # another folder than the recorded one
    error = capsys.readouterr().err
    assert str(old) in error and str(moved) in error and "--relocate" in error

    shutil.copytree(moved, other)
    for file in sorted(other.iterdir())[-2:]:
        file.unlink()
    (other / "DSC0003.ARW").write_bytes(b"another photo")
    rig.footage = other
    assert go(rig, tmp_path, *steps, "--relocate") == 1
    assert "少了 2 张，换了 1 张" in capsys.readouterr().err
    assert listing(tmp_path / "proj") == kept

    decoded, plain = [], rig.decoder
    rig.decoder = lambda path: decoded.append(path) or plain(path)
    rig.footage = moved
    assert go(rig, tmp_path, *steps, "--relocate") == 0
    after = load_project(tmp_path)
    assert after.footage == moved.resolve() and decoded == []
    assert after.keyframes == project.keyframes and after.clip_range == (5, 20)
    assert listing(tmp_path / "proj")["cache/frames.csv"] == kept["cache/frames.csv"]
    assert go(rig, tmp_path, *steps) == 0  # it is needed once
    moved.rename(old)


def mcp_refusal(rig, **arguments):
    """The refusal of the MCP `run`, from a server in this process."""
    server = mcp_server.build_server(mcp_server._State(), rig.reader, rig.decoder, rig)

    async def scenario():
        async with Client(server) as client:
            result = await client.call_tool("run", arguments)
            assert result.is_error
            return result.content[0].text

    return asyncio.run(asyncio.wait_for(scenario(), 60))


@pytest.mark.parametrize(
    ("case", "step"),
    [
        ("photo folder missing", None),
        ("photo folder without ARW", None),
        ("photo folder not readable", None),
        ("film in the photo folder", 7),
        ("film folder missing", 7),
        ("film is a folder", 7),
        ("no ffmpeg", 7),
        ("no space", 7),
    ],
)
def test_wf_ac23_refused_before_any_step(rig, tmp_path, capsys, monkeypatch, case, step):
    """WF-AC23: exit 2 and one text for the CLI, --json and MCP; no step ran, nothing is written."""
    out, footage = tmp_path / "out", rig.footage
    out.mkdir()
    output = out / "x.mp4"
    if case == "photo folder missing":
        footage = tmp_path / "missing"
        says = f"不是文件夹：{footage}"
    elif case == "photo folder without ARW":
        footage = tmp_path / "empty"
        footage.mkdir()
        (footage / "readme.txt").write_text("x", encoding="utf-8")
        says = f"文件夹 {footage} 里没有 ARW 文件"
    elif case == "photo folder not readable":

        def refuse(folder):
            raise PermissionError(13, "Access is denied", str(folder))

        monkeypatch.setattr(headless, "list_arw", refuse)
        says = f"无法读取 {footage}: Access is denied"
    elif case == "film in the photo folder":
        output = footage / "x.mp4"
        says = "不能导出到照片文件夹里面，请另选一个位置"
    elif case == "film folder missing":
        output = tmp_path / "films" / "x.mp4"
        says = f"成片所在的文件夹 {output.parent} 不存在，请另选一个位置"
    elif case == "film is a folder":
        output = out
        says = f"{out} 是一个文件夹，成片需要一个文件名"
    elif case == "no ffmpeg":
        monkeypatch.setenv("LAPSE_FFMPEG", str(tmp_path / "gone.exe"))
        says = t("export.ffmpeg_file_missing", file=tmp_path / "gone.exe")
    else:
        disk(monkeypatch, 43 * 1024**2)
        reason = f"{export.drive_label(tmp_path)}空间不够：中间帧大约需要 72 MB，还差 29 MB"
        says = t("run.no_space_all", error=reason, photos=36)
    before = sorted(tmp_path.rglob("*"))
    command = ["run", str(footage), "-o", str(output)]
    assert entry.main(command) == 2
    printed = capsys.readouterr()
    assert printed.out == "" and printed.err == says + "\n"
    assert entry.main([*command, "--json"]) == 2
    (event,) = map(json.loads, capsys.readouterr().out.splitlines())
    assert event == {"event": "error", "step": step, "code": "bad_args", "message": says}
    text = mcp_refusal(rig, footage=str(footage), output=str(output))
    assert text.endswith(f"bad_args: {says}")
    assert sorted(tmp_path.rglob("*")) == before and rig.calls == []
    if step == 7:  # only the film needs these
        project = str(tmp_path / "proj")
        assert entry.main([*command, "--project", project, "--to", "1"]) == 0


def disk(monkeypatch, free):
    """Every space check sees ``free`` bytes."""
    usage = SimpleNamespace(free=free)
    for check in (export.check_render_space, render.render_export_frames):
        monkeypatch.setitem(check.__kwdefaults__, "disk_usage", lambda path: usage)


@pytest.mark.parametrize("deflicker", ["off", "on"])
def test_exp_ac14_space_for_the_frames_and_the_deflicker_copies(
    rig, tmp_path, monkeypatch, deflicker
):
    """EXP-AC14: one set of frames, two with the deflicker; a byte less is refused before any
    step."""
    each = export.estimate_render_bytes(6, (1920, 1080))
    needed = each * (1 + (deflicker == "on"))
    steps = ("--range", "4,9", "--deflicker", deflicker)
    disk(monkeypatch, needed - 1)
    assert go(rig, tmp_path, *steps) == 2
    assert rig.calls == [] and not (tmp_path / "proj").exists()
    disk(monkeypatch, needed)
    assert go(rig, tmp_path, *steps) == 0
    disk(monkeypatch, needed - each)  # a second run renders nothing again
    assert go(rig, tmp_path, *steps) == 0
    rig.calls.clear()  # but every frame for another resolution
    assert go(rig, tmp_path, *steps, "--resolution", "4k") == 2 and rig.calls == []


def test_the_space_of_a_new_project_counts_every_photo_and_says_so(
    rig, tmp_path, monkeypatch, capsys
):
    disk(monkeypatch, 1)
    assert go(rig, tmp_path) == 2
    assert "--range" in capsys.readouterr().err
    assert go(rig, tmp_path, "--range", "4,9") == 2
    assert "--range" not in capsys.readouterr().err


def test_relocate_without_a_project_makes_none(rig, tmp_path, capsys):
    """A mistyped --project must not start a new project."""
    assert go(rig, tmp_path, "--relocate") == 2
    assert "project.json" in capsys.readouterr().err and not (tmp_path / "proj").exists()


def test_nothing_graded_is_recorded_as_no_grades_so_a_second_read_back_stales_nothing(
    rig, tmp_path
):
    """KF-R6, WF-R2: every key frame holds the camera default (nothing was graded): LC_GRADES is
    recorded as None, not as the key frames' copies of the default, so reading back again does not
    make steps 4 to 6 stale by itself (it fails when the grades are recorded instead of None)."""
    assert go(rig, tmp_path) == 0
    project = load_project(tmp_path)
    assert project.workflow.inputs[Change.LC_GRADES] is None
    assert not any(project.workflow.is_stale(step) for step in (4, 5, 6))
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 0
    project = load_project(tmp_path)
    assert project.workflow.inputs[Change.LC_GRADES] is None
    assert not any(project.workflow.is_stale(step) for step in (4, 5, 6))
    assert project.workflow.status(5) is Status.DONE
