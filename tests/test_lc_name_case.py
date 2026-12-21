"""LC-AC23: step 4's read-back meets Lapse's file names and the catalog's by `name_key`."""

import copy

import pytest

from lapse import guard, headless
from lapse.headless import RunOptions
from lapse.project import open_project, save
from tests.test_run import BASE, rig  # noqa: F401


@pytest.fixture
def staged(rig, tmp_path):  # noqa: F811
    """Two key frames whose catalog names differ from the disk names in case only."""
    project_dir = tmp_path / "proj"
    options = RunOptions(rig.footage, project_dir, tmp_path / "x.mp4", from_step=1, to_step=2)
    run = {"reader": rig.reader, "decoder": rig.decoder, "runner": rig}
    headless.run_headless(options, out=lambda line: None, **run)
    project = open_project(project_dir).project
    names = sorted(project.keyframes)
    for name in names:
        project.keyframes[name] = copy.deepcopy(BASE)
    save(project_dir, project)
    rig.catalog = {name[:-4] + ".arw": 10 + i for i, name in enumerate(names)}
    changed = copy.deepcopy(BASE)
    changed["light"]["exposure"] = 0.7
    rig.gradings = {10: changed}
    return options, run, names


def run_step_3(staged, rig):  # noqa: F811
    options, run, _ = staged
    lines = []
    options = RunOptions(options.footage, options.project, options.output, from_step=3, to_step=3)
    result = headless.run_headless(options, out=lines.append, **run)
    return "\n".join(lines), result


def test_windows_reads_back_a_case_renamed_key_frame(staged, rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(guard, "WINDOWS", True)
    names = staged[2]
    text, result = run_step_3(staged, rig)
    assert "图库中有 2 个关键帧" in text
    assert len(rig.calls_of("develop.get")) == 3  # the base once and two read back
    assert [(c.keyframe, c.params) for c in result.grade_changes] == [
        (names[0], ("light.exposure",))
    ]
    project = open_project(staged[0].project).project
    assert project.keyframes[names[0]]["light"]["exposure"] == 0.7


def test_other_systems_see_no_key_frame_in_the_catalog(staged, rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(guard, "WINDOWS", False)
    text, result = run_step_3(staged, rig)
    assert "图库中有 0 个关键帧" in text
    assert len(rig.calls_of("develop.get")) == 1  # the base only
    assert result.grade_changes == []
