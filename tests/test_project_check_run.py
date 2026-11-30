"""PRJ-R11: a `lapse run` never saves a project that the check then calls damaged, also when
photos have gone since the last run (the UI's SEQ-R12 reconcile rule applies to the run)."""

import json

import pytest

import lapse.__main__ as entry
from lapse.project import PROJECT_FILE, check_project, read_project
from tests.test_fallback_run import _reset_guard, bench  # noqa: F401
from tests.test_run import FOLDER_FRAMES


def run(bench, *extra):  # noqa: F811
    footage, tmp = bench
    return entry.main(
        ["run", str(footage), "--project", str(tmp / "proj"), "-o", str(tmp / "o.mp4"), "--to", "1"]
        + list(extra)
    )


def edit(bench, change):  # noqa: F811
    path = bench[1] / "proj" / PROJECT_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_a_deleted_keyframe_photo_is_dropped_by_the_next_run(bench, capsys):  # noqa: F811
    footage, tmp = bench
    assert run(bench) == 0
    project = tmp / "proj"
    edit(bench, lambda data: data.update(keyframes={"DSC0003.ARW": {"p": [1]}}))
    assert check_project(project) == []
    (footage / "DSC0003.ARW").unlink()
    assert run(bench) == 0
    capsys.readouterr()
    assert check_project(project) == []
    assert read_project(project).keyframes == {}
    assert entry.main(["status", str(project)]) == 0


def test_range_ending_at_a_deleted_last_photo_comes_back_inside(bench, capsys):  # noqa: F811
    footage, tmp = bench
    project = tmp / "proj"
    assert run(bench, "--range", f"0,{FOLDER_FRAMES - 1}") == 0
    for index in range(FOLDER_FRAMES - 2, FOLDER_FRAMES):
        (footage / f"DSC{index:04d}.ARW").unlink()
    assert run(bench) == 0
    capsys.readouterr()
    assert check_project(project) == []
    clip_range = read_project(project).clip_range
    assert clip_range is not None and clip_range[1] < FOLDER_FRAMES - 2
    assert entry.main(["status", str(project)]) == 0


def test_a_keyframe_name_with_a_line_break_stays_on_one_line(bench, capsys):  # noqa: F811
    footage, tmp = bench
    assert run(bench) == 0
    edit(bench, lambda data: data.update(keyframes={"A\nB.ARW": {"p": [1]}}))
    capsys.readouterr()
    assert entry.main(["status", str(tmp / "proj")]) == 2
    assert len(capsys.readouterr().err.splitlines()) == 1


def test_a_top_level_that_is_not_an_object_is_unreadable_everywhere(bench, capsys):  # noqa: F811
    footage, tmp = bench
    project = tmp / "proj"
    assert run(bench) == 0
    argvs = (
        ["status", str(project)],
        ["repair", str(footage), "--project", str(project)],
        ["run", str(footage), "--project", str(project), "-o", str(tmp / "o.mp4"), "--to", "1"],
    )
    codes = []
    for text in ("{oops", "[]"):
        (project / PROJECT_FILE).write_text(text, encoding="utf-8")
        capsys.readouterr()
        codes.append([entry.main(argv) for argv in argvs])
        assert "Traceback" not in capsys.readouterr().err
    assert codes[0] == codes[1] and 0 not in codes[1]
    with pytest.raises(ValueError):
        read_project(project)


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_a_later_step_refuses_changed_photos_and_leaves_the_cache(bench, capsys):  # noqa: F811
    footage, tmp = bench
    project = tmp / "proj"
    assert run(bench) == 0
    edit(bench, lambda data: data.update(keyframes={"DSC0003.ARW": {"p": [1]}}))
    (footage / "DSC0003.ARW").unlink()
    before = snapshot(project)
    capsys.readouterr()
    code = entry.main(
        ["run", str(footage), "--project", str(project), "-o", str(tmp / "o.mp4")]
        + ["--from", "7", "--engine", "fallback", "--resolution", "1080p"]
    )
    assert code == 2
    assert "文件夹里的照片和上次不一样了，请从步骤 1 重新运行" in capsys.readouterr().err
    assert snapshot(project) == before
    assert check_project(project) == []
