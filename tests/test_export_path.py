"""Export output path (EXP-R2) and space check (EXP-R3), EXP-AC path and space."""

import errno
import json
import os
import subprocess
import sys
from collections import namedtuple
from dataclasses import replace
from pathlib import Path, PureWindowsPath

import pytest

from lapse import export, guard
from lapse.core.export_settings import update_export_settings
from lapse.export import (
    OUTPUT_IN_PHOTO_FOLDER,
    InsufficientSpaceError,
    check_output,
    check_render_space,
    default_file_name,
    default_output_dir,
    estimate_render_bytes,
    load_last_dir,
    save_last_dir,
)
from lapse.lightcraft import LightCraftConfig, LightCraftRenderError
from lapse.render import render_export_frames, render_frames
from lapse.ui_session import Session
from lapse.ui_state import apply_patch, build_state, state_json, state_payload
from tests.test_render import Runner, build, env, make_params  # noqa: F401
from tests.test_ui_session import made  # noqa: F401

GB = 1024**3
Usage = namedtuple("Usage", "total used free")
CONFIG = LightCraftConfig(cli=None, app=None, missing=())


def fake_disk(free):
    return lambda path: Usage(100 * GB, 100 * GB - free, free)


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


def test_default_file_name():
    assert default_file_name("2024-0312", (1920, 1080), 25) == "2024-0312_1080p25.mp4"
    assert default_file_name("2024-0312", (3840, 2160), 30) == "2024-0312_2160p30.mp4"
    assert default_file_name("2024-0312", (1080, 1920), 25) == "2024-0312_1080p25.mp4"


def test_default_output_dir(tmp_path, monkeypatch):
    parent = tmp_path / "shoots"
    photo = parent / "2024-0312"
    photo.mkdir(parents=True)
    last = tmp_path / "last"
    last.mkdir()
    videos = tmp_path / "Videos"
    assert default_output_dir(photo, last, videos) == last
    assert default_output_dir(photo, tmp_path / "missing", videos) == parent
    assert default_output_dir(photo, None, videos) == parent
    assert default_output_dir(photo, photo / ".lapse", videos) == parent
    inside = photo / "out"
    inside.mkdir()
    assert default_output_dir(photo, inside, videos) == parent
    monkeypatch.setattr(os, "access", lambda path, mode: False)
    assert default_output_dir(photo, last, videos) == videos


def test_default_output_dir_root_parent_falls_to_videos(tmp_path):
    root = Path(tmp_path.anchor)
    assert default_output_dir(root / "photos", None, tmp_path / "Videos") == tmp_path / "Videos"


def test_last_dir_file(tmp_path):
    file = tmp_path / "home" / "export.json"
    assert load_last_dir(file) is None
    guard.init([tmp_path / "footage"])
    save_last_dir(file, tmp_path / "out")
    assert json.loads(file.read_text(encoding="utf-8")) == {"last_dir": str(tmp_path / "out")}
    assert load_last_dir(file) == tmp_path / "out"
    file.write_text("{broken", encoding="utf-8")
    assert load_last_dir(file) is None
    file.write_text("[]", encoding="utf-8")
    assert load_last_dir(file) is None


def test_check_output(tmp_path):
    parent = tmp_path / "shoots"
    photo = parent / "2024-0312"
    photo.mkdir(parents=True)
    (parent / "2024-0312b").mkdir()
    for refused in (
        photo / "x.mp4",
        photo / ".lapse" / "x.mp4",
        photo / "sub" / "x.mp4",
        photo / ".." / photo.name / "x.mp4",
    ):
        assert check_output(refused, photo) == OUTPUT_IN_PHOTO_FOLDER
    assert OUTPUT_IN_PHOTO_FOLDER == "不能导出到照片文件夹里面，请另选一个位置"
    assert check_output(parent / "x.mp4", photo) is None
    assert check_output(parent / "2024-0312b" / "x.mp4", photo) is None
    assert "不存在" in check_output(parent / "films" / "x.mp4", photo)
    assert "是一个文件夹" in check_output(parent / "2024-0312b", photo)


def test_check_output_through_a_link(tmp_path):
    from tests.test_guard import _link_dir

    photo = tmp_path / "photo"
    photo.mkdir()
    link = tmp_path / "link"
    _link_dir(photo, link)
    assert check_output(link / "x.mp4", photo) == OUTPUT_IN_PHOTO_FOLDER


def test_check_output_compares_case_insensitively_on_windows(tmp_path, monkeypatch):
    photo = tmp_path / "Photo"
    photo.mkdir()
    monkeypatch.setattr(guard, "WINDOWS", True)
    assert check_output(tmp_path / "PHOTO" / "x.mp4", photo) == OUTPUT_IN_PHOTO_FOLDER
    monkeypatch.setattr(guard, "WINDOWS", False)
    (tmp_path / "PHOTO").mkdir(exist_ok=True)
    assert check_output(tmp_path / "PHOTO" / "x.mp4", photo) in (None, OUTPUT_IN_PHOTO_FOLDER)


def test_estimate_scales_with_frames_and_pixels():
    one = estimate_render_bytes(1, (1920, 1080))
    assert estimate_render_bytes(100, (1920, 1080)) == 100 * one
    assert estimate_render_bytes(100, (3840, 2160)) == 4 * 100 * one


def test_check_render_space_message(tmp_path):
    with pytest.raises(InsufficientSpaceError) as raised:
        check_render_space(tmp_path, 21 * GB, disk_usage=fake_disk(15 * GB))
    error = raised.value
    assert error.drive in str(error)
    assert "中间帧大约需要 21 GB" in str(error) and "还差 6 GB" in str(error)
    assert (error.needed, error.missing) == (21 * GB, 6 * GB)
    check_render_space(tmp_path, 15 * GB, disk_usage=fake_disk(15 * GB))
    with pytest.raises(InsufficientSpaceError, match="还差 1 GB"):
        check_render_space(tmp_path, 16 * GB, disk_usage=fake_disk(15 * GB))
    with pytest.raises(InsufficientSpaceError, match="还差 1 MB"):
        check_render_space(tmp_path, 15 * GB + 1, disk_usage=fake_disk(15 * GB))
    with pytest.raises(InsufficientSpaceError, match="大约需要 100 MB，还差 50 MB"):
        check_render_space(tmp_path, 100 * 1024**2, disk_usage=fake_disk(50 * 1024**2))


def test_drive_label_windows_form(monkeypatch):
    class Windows(PureWindowsPath):
        def absolute(self):
            return self

    monkeypatch.setattr(export, "Path", Windows)
    assert export.drive_label("F:\\work\\.lapse") == "F: 盘"


def test_drive_label_without_drive_is_a_folder(tmp_path):
    label = export.drive_label(tmp_path)
    assert label.endswith(" 盘") and label != " 盘"


def test_space_refusal_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", "/opt/lightcraft/lightcraft-cli")
    footage = tmp_path / "footage"
    footage.mkdir()
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "base.json").write_text("{}", encoding="utf-8")
    guard.init([footage])
    from lapse.render import build_frames
    from tests.test_render import BASE, make_project

    (proj / "base.json").write_text(json.dumps(BASE), encoding="utf-8")
    project, names, lum, exp = make_project(footage)
    frames = build_frames(proj, project, names, lum, exp, runner=Runner())
    runner = Runner()
    with pytest.raises(InsufficientSpaceError):
        render_export_frames(proj, project, frames, runner=runner, disk_usage=fake_disk(0))
    assert runner.calls == []
    assert not (proj / "render").exists() and not (proj / "settings").exists()
    render_export_frames(proj, project, frames, runner=runner, disk_usage=fake_disk(10**12))
    assert len(runner.render_calls()) == 12


def test_resumed_render_needs_no_space(env):  # noqa: F811
    _, proj = env
    project, frames = build(env)
    render_export_frames(proj, project, frames, runner=Runner())
    again = Runner()
    render_export_frames(proj, project, frames, runner=again, disk_usage=fake_disk(0))
    assert again.calls == []
    frames[3] = replace(frames[3], params=make_params(5.0))
    with pytest.raises(InsufficientSpaceError):
        render_export_frames(proj, project, frames, runner=again, disk_usage=fake_disk(0))
    assert again.calls == []
    one = estimate_render_bytes(1, project.export.size)
    render_export_frames(proj, project, frames, runner=again, disk_usage=fake_disk(one))
    assert len(again.render_calls()) == 1


def test_enospc_during_render_names_the_drive(env):  # noqa: F811
    _, proj = env
    project, frames = build(env)

    def hook(args, cancelled):
        (proj / "render" / "IMG 000.jpg").write_bytes(b"partial")
        raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.raises(InsufficientSpaceError, match="空间写满了，导出中断") as raised:
        render_export_frames(proj, project, frames, runner=Runner(hook=hook))
    assert raised.value.drive in str(raised.value)
    assert not list((proj / "render").glob("*.jpg"))  # no frame without a success result stays


def test_failed_render_with_a_full_disk_is_a_space_error(env):  # noqa: F811
    _, proj = env
    project, frames = build(env)
    with pytest.raises(InsufficientSpaceError, match="空间写满了，导出中断"):
        render_frames(
            proj, project, frames, size=1920, quality=95, runner=Runner(exit_code=1),
            disk_usage=fake_disk(0),
        )  # fmt: skip
    assert not list((proj / "render").glob("*.part.jpg"))


def test_failed_render_with_room_is_a_render_error(env):  # noqa: F811
    _, proj = env
    project, frames = build(env)
    with pytest.raises(LightCraftRenderError, match=r"IMG \d+\.ARW"):
        render_export_frames(
            proj, project, frames, runner=Runner(exit_code=1), disk_usage=fake_disk(10**12)
        )
    assert not list((proj / "render").glob("*.part.jpg"))


def opened_project(footage, **export_fields):
    from lapse.core.project import Project

    project = Project(footage=footage)
    if export_fields:
        update_export_settings(project, **export_fields)
    return project


def test_build_state_export_output(tmp_path):
    photo = tmp_path / "shoots" / "2024-0312"
    photo.mkdir(parents=True)
    out = tmp_path / "out"
    out.mkdir()
    default = str(out / "2024-0312_1080p30.mp4")
    state = build_state(opened_project(photo), CONFIG, export_dir=out)
    assert state["project"]["export_output"] == {
        "path": default,
        "default": True,
        "reason": None,
        "allowed": True,
    }
    portrait = build_state(
        opened_project(photo, fps=25), CONFIG, export_dir=out, export_frame=(2000, 3000)
    )
    assert portrait["project"]["export_output"]["path"] == str(out / "2024-0312_1080p25.mp4")
    inside = str(photo / "x.mp4")
    refused = build_state(opened_project(photo, output=inside), CONFIG, export_dir=out)
    assert refused["project"]["export_output"] == {
        "path": inside,
        "default": False,
        "reason": OUTPUT_IN_PHOTO_FOLDER,
        "allowed": False,
    }
    state_json(refused)
    assert apply_patch(
        state,
        {"d": {"project": {"d": {"export_output": {"s": refused["project"]["export_output"]}}}}},
    ) == {
        **state,
        "project": {**state["project"], "export_output": refused["project"]["export_output"]},
    }
    assert build_state(None, CONFIG)["project"] is None


def test_state_payload_round_trips_an_export_output_change(tmp_path):
    photo = tmp_path / "2024-0312"
    photo.mkdir()
    old = build_state(opened_project(photo), CONFIG, export_dir=tmp_path)
    new = build_state(
        opened_project(photo, output=str(photo / "x.mp4")), CONFIG, export_dir=tmp_path
    )
    payload = json.loads(state_payload(old, new))
    assert apply_patch(old, payload["patch"]) == new


def test_session_set_export_output(made, tmp_path):  # noqa: F811
    footage, project_dir = made
    export_file = tmp_path / "home" / "export.json"
    session = Session(tmp_path / "home" / "recent.json", export_file=export_file)
    assert session.open_dir(project_dir)
    state = session.state(CONFIG)
    assert state["project"]["export_output"]["default"] is True
    out = tmp_path / "out"
    out.mkdir()
    chosen = str(out / "film.mp4")
    assert session.set_export_output(chosen)
    assert json.loads(export_file.read_text(encoding="utf-8")) == {"last_dir": str(out)}
    node = session.state(CONFIG)["project"]["export_output"]
    assert node == {"path": chosen, "default": False, "reason": None, "allowed": True}
    assert session.project.export.output == chosen
    assert not any(session.project.workflow.is_stale(step) for step in range(1, 8))
    session.close()
    assert (
        Session(tmp_path / "home" / "recent2.json", export_file=export_file).last_export_dir == out
    )


def test_session_refused_output_is_stored_without_a_last_dir(made, tmp_path):  # noqa: F811
    footage, project_dir = made
    export_file = tmp_path / "home" / "export.json"
    session = Session(tmp_path / "home" / "recent.json", export_file=export_file)
    assert session.open_dir(project_dir)
    inside = str(footage / "x.mp4")
    assert session.set_export_output(inside)
    node = session.state(CONFIG)["project"]["export_output"]
    assert node["allowed"] is False and node["reason"] == OUTPUT_IN_PHOTO_FOLDER
    assert session.project.export.output == inside
    assert not export_file.exists()
    session.close()


def test_import_does_not_load_qt():
    code = "import sys, lapse.export, lapse.render, lapse.ui_state; assert 'PySide6' not in sys.modules"  # noqa: E501
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def test_no_test_touches_the_users_real_export_file(made, tmp_path, monkeypatch):  # noqa: F811
    footage, project_dir = made
    real = Path.home() / ".lapse" / "export.json"
    before = real.read_bytes() if real.exists() else None
    session = Session(tmp_path / "home" / "recent.json")  # no export file: the default resolves
    assert session.export_file != real and export.default_export_file() != real
    assert session.open_dir(project_dir)
    out = tmp_path / "out"
    out.mkdir()
    assert session.set_export_output(str(out / "film.mp4"))
    assert json.loads(session.export_file.read_text(encoding="utf-8")) == {"last_dir": str(out)}
    session.close()
    after = real.read_bytes() if real.exists() else None
    assert after == before
    monkeypatch.undo()  # the real default is Path.home() based
    assert export.default_export_file() == Path.home() / ".lapse" / "export.json"
