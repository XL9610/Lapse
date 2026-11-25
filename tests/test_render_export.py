"""Export-size intermediate render (EXP-AC8)."""

from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from lapse.core.export_settings import ExportSettingsError, update_export_settings
from lapse.core.workflow import Change
from lapse.render import render_export_frames
from tests.test_render import Runner, build, env, make_params  # noqa: F401


def option(call, name):
    args = call[0]
    return args[args.index(name) + 1]


def test_sizes_and_outputs(env):  # noqa: F811
    _, proj = env
    project, frames = build(env)
    for size, long_edge in (((1920, 1080), "1920"), ((3840, 2160), "3840")):
        update_export_settings(project, size=size)
        runner = Runner()
        render_export_frames(proj, project, frames, runner=runner)
        assert len(runner.render_calls()) == 12
        for call in runner.render_calls():
            assert option(call, "--size") == long_edge
            assert option(call, "--quality") == "95"
            out = Path(option(call, "-o"))
            assert out.name.endswith(".part.jpg") and out.parent == proj / "render"
        assert len(list((proj / "render").glob("*.jpg"))) == 12
        assert not list((proj / "render").glob("*.part.jpg"))


def test_resume_and_size_change(env):  # noqa: F811
    footage, proj = env
    project, frames = build(env)
    render_export_frames(proj, project, frames, runner=Runner())
    again = Runner()
    render_export_frames(proj, project, frames, runner=again)
    assert again.calls == []
    frames[3] = replace(frames[3], params=make_params(5.0))
    one = Runner()
    render_export_frames(proj, project, frames, runner=one)
    assert len(one.render_calls()) == 1
    update_export_settings(project, size=(3840, 2160))
    every = Runner()
    render_export_frames(proj, project, frames, runner=every)
    assert len(every.render_calls()) == 12


def test_invalid_size_raises_first(env):  # noqa: F811
    _, proj = env
    project, frames = build(env)
    project.export.size = (1280, 720)
    runner = Runner()
    with pytest.raises(ExportSettingsError, match="size"):
        render_export_frames(proj, project, frames, runner=runner)
    assert runner.calls == []
    assert list((proj / "settings").iterdir()) == []
    assert list((proj / "render").iterdir()) == []


def test_kept_stale_deflicker_still_renders(env):  # noqa: F811
    _, proj = env
    project, frames = build(env)
    project.workflow.complete(6)
    update_export_settings(project, apply_deflicker=True)
    project.workflow.set_input(Change.DEFLICKER_PARAMS, "changed")
    runner = Runner()
    render_export_frames(proj, project, frames, runner=runner)
    assert len(runner.render_calls()) == 12


@pytest.mark.parametrize("portrait", [False, True])
def test_size_is_the_long_edge_in_both_orientations(env, portrait):  # noqa: F811
    _, proj = env
    project, frames = build(env)

    class Orienting(Runner):
        def __call__(self, args, *, outputs, cwd, cancelled=None):
            result = super().__call__(args, outputs=outputs, cwd=cwd, cancelled=cancelled)
            size = (60, 90) if portrait else (90, 60)
            Image.new("RGB", size).save(Path(args[args.index("-o") + 1]))
            return result

    for size, long_edge in (((1920, 1080), "1920"), ((3840, 2160), "3840")):
        update_export_settings(project, size=size)
        runner = Orienting()
        render_export_frames(proj, project, frames, runner=runner)
        assert {option(call, "--size") for call in runner.render_calls()} == {long_edge}
