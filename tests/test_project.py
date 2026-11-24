"""Project folder: PRJ-AC2 round trip, PRJ-AC3 interrupted save, schema refusal, missing footage,
the PRJ-R2 layout from `create`, and the codec's type round trip."""

import json
from pathlib import Path

import numpy as np
import pytest

from lapse import guard, project
from lapse.core.project import (
    SCHEMA_VERSION,
    DeflickerSettings,
    ExportSettings,
    LevelSettings,
    NewerSchemaError,
    Project,
    from_dict,
    to_dict,
)
from lapse.core.workflow import Change, Status, Workflow
from lapse.project import FOLDERS, PROJECT_FILE, create, open_project, relocate_footage, save


@pytest.fixture(autouse=True)
def _reset_guard():
    guard.reset()
    yield
    guard.reset()


@pytest.fixture
def footage(tmp_path):
    folder = tmp_path / "footage"
    folder.mkdir()
    for name in ("IMG_0001.CR3", "IMG_0002.CR3"):
        (folder / name).write_bytes(b"raw" * 10)
    return folder


@pytest.fixture
def project_dir(tmp_path):
    return tmp_path / "project"


def _listing(folder):
    return {
        p.relative_to(folder).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(folder.rglob("*"))
    }


def _keyframes():
    return {
        "IMG_0001.CR3": {"exposure": 0.5, "wb": {"temp": 5600, "tint": (1, -2)}},
        "日落_0100.CR3": {"exposure": -1.25, "curve": [[0, 0], [255, 250]], "note": "晚霞"},
    }


def _edited(base: Project) -> Project:
    """``base`` with every field changed and steps 4 and 5 stale."""
    p = Project(
        footage=base.footage,
        clip_range=(3, 120),
        keyframes=_keyframes(),
        level=LevelSettings(enabled=False, strength=62.5),
        deflicker=DeflickerSettings(threshold=0.07, radius=4, strength=80.0),
        export=ExportSettings(
            size=(3840, 2160),
            fps=25,
            crf=20,
            apply_deflicker=True,
            engine="fallback",
            output="输出/final.mp4",
        ),
    )
    wf = p.workflow
    wf.set_input(Change.CLIP_RANGE, (3, 120))
    wf.set_input(Change.KEYFRAMES, _keyframes())
    wf.set_input(Change.LC_GRADES, {"IMG_0001.CR3": ("grade-a", 1), "nested": [(1.5, None)]})
    wf.set_input(Change.LEVEL, (False, 62.5))
    wf.set_input(Change.DEFLICKER_PARAMS, {"threshold": 0.07, "radius": 4, "strength": 80.0})
    wf.set_input(Change.EXPORT_SETTINGS, {"size": (3840, 2160), "fps": 25})
    wf.complete(4)
    wf.complete(5)
    wf.mark_not_needed(6)
    wf.set_input(Change.CLIP_RANGE, (5, 120))
    return p


def test_ac2_save_and_reopen_keeps_state(footage, project_dir):
    p = _edited(create(project_dir, footage))
    stale, causes = p.workflow.stale_steps(), {n: p.workflow.stale_causes(n) for n in range(1, 8)}
    assert stale == {4, 5}
    save(project_dir, p)
    guard.reset()

    opened = open_project(project_dir)
    q = opened.project
    assert opened.footage_missing is False
    assert q == p
    assert isinstance(q.clip_range, tuple)
    assert isinstance(q.export.size, tuple)
    assert isinstance(q.workflow.inputs[Change.CLIP_RANGE], tuple)
    assert isinstance(q.keyframes["IMG_0001.CR3"]["wb"]["tint"], tuple)
    assert all(type(step) is int for step in q.workflow.steps)
    assert all(isinstance(r.status, Status) for r in q.workflow.steps.values())
    assert q.workflow.status(6) is Status.NOT_NEEDED
    assert q.workflow.stale_steps() == stale
    assert {n: q.workflow.stale_causes(n) for n in range(1, 8)} == causes


def test_ac2_file_is_utf8_with_non_ascii_names(footage, project_dir):
    save(project_dir, _edited(create(project_dir, footage)))
    text = (project_dir / PROJECT_FILE).read_text(encoding="utf-8")
    assert "日落_0100.CR3" in text
    assert json.loads(text)["schema_version"] == SCHEMA_VERSION


def test_ac3_failed_replace_keeps_old_file(footage, project_dir, monkeypatch):
    original = create(project_dir, footage)

    def fail(src, dst):
        raise OSError("power cut")

    monkeypatch.setattr(project, "replace", fail)
    with pytest.raises(OSError, match="power cut"):
        save(project_dir, _edited(original))
    monkeypatch.undo()
    assert open_project(project_dir).project == original


def test_ac3_partial_temp_write_keeps_old_file(footage, project_dir, monkeypatch):
    original = create(project_dir, footage)

    def partial(target, text, encoding="utf-8"):
        guard.write_text(target, text[: len(text) // 2], encoding=encoding)
        raise OSError("disk full")

    monkeypatch.setattr(project, "write_text", partial)
    with pytest.raises(OSError, match="disk full"):
        save(project_dir, _edited(original))
    monkeypatch.undo()
    assert (project_dir / "project.json.tmp").exists()
    assert open_project(project_dir).project == original


def test_newer_schema_is_refused(footage, project_dir):
    create(project_dir, footage)
    data = json.loads((project_dir / PROJECT_FILE).read_text(encoding="utf-8"))
    data["schema_version"] = SCHEMA_VERSION + 1
    guard.write_text(project_dir / PROJECT_FILE, json.dumps(data))
    guard.reset()

    with pytest.raises(NewerSchemaError) as err:
        open_project(project_dir)
    assert str(SCHEMA_VERSION + 1) in str(err.value)
    assert str(SCHEMA_VERSION) in str(err.value)
    assert "newer Lapse" in str(err.value)
    with pytest.raises(guard.GuardNotInitialisedError):
        guard.check_write(project_dir / "x")


@pytest.mark.parametrize("version", [None, 0, "1", 1.0, True])
def test_invalid_schema_version_is_refused(version):
    data = to_dict(Project(footage=Path("f").absolute()))
    if version is None:
        del data["schema_version"]
    else:
        data["schema_version"] = version
    with pytest.raises(ValueError):
        from_dict(data)


def test_missing_footage_still_opens_and_relocates(footage, project_dir, tmp_path):
    p = _edited(create(project_dir, footage))
    save(project_dir, p)
    guard.reset()
    footage.rename(tmp_path / "moved")

    opened = open_project(project_dir)
    assert opened.footage_missing is True
    assert opened.project == p
    with pytest.raises(guard.FootageWriteError):
        guard.check_write(footage / "x")

    new_footage = tmp_path / "new-footage"
    new_footage.mkdir()
    relocated = relocate_footage(project_dir, opened.project, new_footage)
    assert relocated.footage == new_footage.resolve()
    assert opened.project.footage == p.footage
    with pytest.raises(guard.FootageWriteError):
        guard.check_write(new_footage / "IMG_0001.CR3")
    guard.reset()

    reopened = open_project(project_dir)
    assert reopened.footage_missing is False
    assert reopened.project.footage == new_footage.resolve()
    reopened.project.footage = p.footage
    assert reopened.project == p


def test_relocate_footage_refuses_missing_folder(footage, project_dir, tmp_path):
    p = create(project_dir, footage)
    with pytest.raises(FileNotFoundError):
        relocate_footage(project_dir, p, tmp_path / "nowhere")


def test_create_builds_layout_without_touching_footage(footage, project_dir):
    before = _listing(footage)
    p = create(project_dir, footage)
    assert (project_dir / PROJECT_FILE).is_file()
    for folder in FOLDERS:
        assert (project_dir / folder).is_dir()
        assert all(x.is_dir() for x in (project_dir / folder).iterdir())
    data = json.loads((project_dir / PROJECT_FILE).read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    assert p.footage == footage.resolve()
    assert p.footage.is_absolute()
    assert sorted(x.name for x in project_dir.iterdir()) == sorted(
        [PROJECT_FILE, *(f for f in FOLDERS if "/" not in f)]
    )
    assert _listing(footage) == before


def test_create_inside_footage_is_refused(footage, tmp_path):
    before = _listing(footage)
    with pytest.raises(guard.FootageWriteError):
        create(footage / "project", footage)
    with pytest.raises(guard.FootageWriteError):
        create(footage, footage)
    assert _listing(footage) == before
    assert sorted(x.name for x in tmp_path.iterdir()) == ["footage"]


def test_create_refuses_existing_project(footage, project_dir):
    create(project_dir, footage)
    before = (project_dir / PROJECT_FILE).read_bytes()
    with pytest.raises(FileExistsError):
        create(project_dir, footage)
    assert (project_dir / PROJECT_FILE).read_bytes() == before


def test_create_refuses_missing_footage(project_dir, tmp_path):
    with pytest.raises(FileNotFoundError):
        create(project_dir, tmp_path / "nowhere")
    assert not project_dir.exists()


def test_open_ignores_leftover_temp_file(footage, project_dir):
    original = create(project_dir, footage)
    guard.write_text(project_dir / "project.json.tmp", "{ not json")
    guard.reset()
    assert open_project(project_dir).project == original


def test_codec_round_trips_types():
    wf = Workflow()
    values = {
        Change.CLIP_RANGE: (1, 2),
        Change.KEYFRAMES: {"a": [1, (2, (3.5, "x")), {"b": None}], "c": True},
        Change.LC_GRADES: {"$tuple": [1, 2]},
        Change.LEVEL: {"$dict": {"k": (1,)}},
        Change.DEFLICKER_PARAMS: [(), [], {}, 0.0, -1, False],
        Change.EXPORT_SETTINGS: None,
    }
    for change, value in values.items():
        wf.set_input(change, value)
    wf.complete(4)
    p = Project(footage=Path("f").absolute(), workflow=wf)
    data = json.loads(json.dumps(to_dict(p)))
    q = from_dict(data)
    assert q == p
    for change, value in values.items():
        assert q.workflow.inputs[change] == value
        assert q.workflow.steps[4].basis.get(change, value) == value
    assert type(q.workflow.inputs[Change.CLIP_RANGE]) is tuple
    assert type(q.workflow.inputs[Change.LC_GRADES]) is dict
    assert type(q.workflow.inputs[Change.LEVEL]["$dict"]["k"]) is tuple
    assert type(q.workflow.inputs[Change.DEFLICKER_PARAMS][0]) is tuple
    assert type(q.workflow.inputs[Change.DEFLICKER_PARAMS][1]) is list
    assert type(q.workflow.inputs[Change.DEFLICKER_PARAMS][5]) is bool


@pytest.mark.parametrize(
    "value",
    [np.zeros(3), {1, 2}, {"a": np.float64(1.0)}, [frozenset()], {1: "int key"}, Status.DONE],
    ids=["ndarray", "set", "np-float", "frozenset", "int-key", "enum"],
)
def test_codec_typeerror_for_unsupported_values(value):
    p = Project(footage=Path("f").absolute())
    p.workflow.set_input(Change.LC_GRADES, value)
    with pytest.raises(TypeError):
        to_dict(p)


def test_codec_typeerror_in_basis():
    p = Project(footage=Path("f").absolute())
    p.workflow.set_input(Change.CLIP_RANGE, {1, 2})
    p.workflow.complete(4)
    p.workflow.set_input(Change.CLIP_RANGE, None)
    with pytest.raises(TypeError):
        to_dict(p)
