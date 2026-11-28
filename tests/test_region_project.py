"""SEQ-AC17: `Project.region` in project.json and `Change.REGION` in the workflow (WF-R2)."""

import json

import pytest

from lapse import guard
from lapse.core.project import Project, from_dict, to_dict
from lapse.core.workflow import STALE_TABLE, Change
from lapse.project import create, open_project, save
from lapse.ui_state import STALE_REASONS

REGION = (0.25, 0.0, 0.75, 0.5)


@pytest.fixture(autouse=True)
def _reset_guard():
    guard.reset()
    yield
    guard.reset()


def finished(region=None):
    project = Project(footage="x")
    workflow = project.workflow
    project.region = region
    workflow.set_input(Change.REGION, region)
    for step in range(1, 7):
        workflow.complete(step)
    return project


def test_region_survives_save_and_open(tmp_path):
    footage = tmp_path / "f"
    footage.mkdir()
    guard.init([footage])
    project = create(tmp_path / "p", footage)
    project.region = REGION
    save(tmp_path / "p", project)
    assert open_project(tmp_path / "p").project.region == REGION
    raw = json.loads((tmp_path / "p" / "project.json").read_text(encoding="utf-8"))
    assert raw["region"] == {"$tuple": [0.25, 0.0, 0.75, 0.5]}


def test_old_project_has_no_region_and_is_not_rewritten_or_made_stale(tmp_path):
    data = to_dict(finished())
    del data["region"]
    for record in data["workflow"]["steps"].values():
        record["basis"].pop("REGION", None)
    data["workflow"]["inputs"].pop("REGION", None)
    path = tmp_path / "project.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    opened = from_dict(json.loads(before))
    assert opened.region is None
    assert path.read_bytes() == before
    workflow = opened.workflow
    assert not workflow.stale_steps()
    assert all(workflow.status(s).name == "DONE" for s in range(1, 7))
    assert workflow.steps[4].basis[Change.REGION] is None
    # the first change: adopting the old value keeps the steps current until the setting moves
    workflow.adopt_unrecorded(Change.REGION, None)
    workflow.set_input(Change.REGION, REGION)
    assert workflow.stale_causes(4) == [Change.REGION] and workflow.is_stale(6)


def test_region_change_makes_steps_4_to_6_stale_and_changing_back_restores():
    assert STALE_TABLE[Change.REGION] == frozenset({4, 5, 6})
    assert Change.REGION in STALE_REASONS and STALE_REASONS[Change.REGION]
    project = finished()
    workflow = project.workflow
    workflow.set_input(Change.REGION, REGION)
    assert {s for s in range(1, 8) if workflow.is_stale(s)} == {4, 5, 6}
    assert all(workflow.stale_causes(s) == [Change.REGION] for s in (4, 5, 6))
    workflow.set_input(Change.REGION, [0.25, 0, 0.75, 0.5])  # a list read back from JSON
    assert workflow.stale_causes(4) == [Change.REGION]
    workflow.set_input(Change.REGION, None)
    assert not workflow.stale_steps()


def test_region_recorded_in_the_basis_compares_equal_after_a_json_round_trip():
    project = finished(REGION)
    again = from_dict(json.loads(json.dumps(to_dict(project))))
    assert again.region == REGION and not again.workflow.stale_steps()
    again.workflow.set_input(Change.REGION, None)
    assert again.workflow.stale_causes(5) == [Change.REGION]
