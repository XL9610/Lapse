"""Export settings validation (EXP-AC7)."""

import pytest

from lapse.core.export_settings import ExportSettingsError, update_export_settings
from lapse.core.project import Project, from_dict, to_dict
from lapse.core.workflow import Change, Status, export_check


def make():
    return Project(footage="footage")


def test_defaults():
    e = make().export
    assert (e.size, e.fps, e.crf, e.engine, e.apply_deflicker) == (
        (1920, 1080),
        30,
        18,
        "lightcraft",
        False,
    )


@pytest.mark.parametrize(
    ("field", "good", "bad"),
    [
        ("size", [(1920, 1080), (3840, 2160)], [(1280, 720), (3840, 1080), [1920, 1080]]),
        ("fps", [24, 25, 30], [0, 23, 60, 25.0, True]),
        ("crf", [14, 18, 28], [13, 29, 18.5, True]),
        ("engine", ["lightcraft", "fallback"], ["", "x264"]),
    ],
)
def test_values(field, good, bad):
    p = make()
    for value in good:
        update_export_settings(p, **{field: value})
        assert getattr(p.export, field) == value
    before = p.export
    for value in bad:
        with pytest.raises(ExportSettingsError, match=field):
            update_export_settings(p, **{field: value})
        assert p.export == before


def test_output():
    p = make()
    update_export_settings(p, output="a.mp4")
    update_export_settings(p, output=None)
    with pytest.raises(ExportSettingsError, match="output"):
        update_export_settings(p, output=3)


def test_deflicker_needs_step_6():
    p = make()
    w = p.workflow
    with pytest.raises(ExportSettingsError, match="apply_deflicker"):
        update_export_settings(p, apply_deflicker=True)
    w.mark_not_needed(6)
    assert w.status(6) is Status.NOT_NEEDED
    with pytest.raises(ExportSettingsError):
        update_export_settings(p, apply_deflicker=True)
    w.set_input(Change.DEFLICKER_PARAMS, 1)
    w.complete(6)
    update_export_settings(p, apply_deflicker=True)
    assert p.export.apply_deflicker
    update_export_settings(p, apply_deflicker=False)
    w.set_input(Change.DEFLICKER_PARAMS, 2)
    with pytest.raises(ExportSettingsError):
        update_export_settings(p, apply_deflicker=True)


def test_stale_deflicker_is_kept_and_reported():
    p = make()
    p.workflow.complete(6)
    update_export_settings(p, apply_deflicker=True)
    p.workflow.set_input(Change.DEFLICKER_PARAMS, "changed")
    assert p.export.apply_deflicker
    assert 6 in export_check(p.workflow, True).rerun
    update_export_settings(p, fps=25)
    assert p.export.fps == 25 and p.export.apply_deflicker
    update_export_settings(
        p,
        size=(1920, 1080),
        fps=24,
        crf=18,
        apply_deflicker=True,
        engine="lightcraft",
        output=None,
    )
    assert p.export.fps == 24 and p.export.apply_deflicker
    update_export_settings(p, apply_deflicker=False)
    with pytest.raises(ExportSettingsError, match="apply_deflicker"):
        update_export_settings(p, apply_deflicker=True)


def test_rejected_call_changes_nothing():
    p = make()
    update_export_settings(p, fps=25)
    before, inputs = p.export, dict(p.workflow.inputs)
    with pytest.raises(ExportSettingsError, match="crf"):
        update_export_settings(p, fps=24, crf=99)
    assert p.export == before
    assert p.workflow.inputs == inputs


def test_valid_update_makes_nothing_stale_and_round_trips():
    p = make()
    for step in (4, 5, 6):
        p.workflow.complete(step)
    update_export_settings(p, size=(3840, 2160), crf=20, apply_deflicker=True, output="x.mp4")
    assert p.workflow.stale_steps() == set()
    assert from_dict(to_dict(p)).export == p.export


def test_marks_and_tokens_round_trip_and_old_files_load():
    p = make()
    for step in range(1, 8):
        p.workflow.complete(step)
    p.workflow.reset_to_available(5)
    back = from_dict(to_dict(p))
    assert back.workflow == p.workflow
    assert back.workflow.upstream_causes(6) == [5]
    data = to_dict(p)
    for key in ("runs", "exported"):
        del data["workflow"][key]
    for record in data["workflow"]["steps"].values():
        record.pop("upstream", None)
    old = from_dict(data).workflow
    assert old.runs == {} and old.exported == {}
    assert not old.is_stale(7)
