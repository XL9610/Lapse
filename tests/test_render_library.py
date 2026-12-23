"""LC-AC35 (rendering part), LC-AC36 and LC-AC10/LC-AC11 in their new form: frames are rendered from
the render libraries in two passes, never by `render` (spec 12 LC-R18 items 4 and 5, LC-R19,
LC-R20 items 2 and 4), with the stand-in CLI of `tests/lc_libraries.py`."""

import json
import threading
from pathlib import Path

import pytest

from lapse import guard
from lapse.lightcraft import LibraryBusyError, LightCraftRenderError
from lapse.render import render_frames
from lapse.render_library import RENDER_LIBRARIES, ReadBackMismatch
from tests.lc_libraries import LibraryRunner
from tests.test_render import build, env, make_params, make_project  # noqa: F401

N = 8


def commands_of(runner, kind):
    """The script runs of a pass: ("write", ...) is pass 1, ("export", ...) is pass 2."""
    first = "library.select" if kind == "write" else "app.export"
    return [(lib, cmds) for lib, cmds in runner.libraries.scripts if cmds[0]["command"] == first]


def test_there_are_exactly_two_libraries_split_by_position(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    runner = LibraryRunner()
    render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    assert RENDER_LIBRARIES == 2
    libraries = sorted({lib for lib, _ in runner.libraries.scripts})
    assert libraries == [str(proj / "cache" / f"render-library-{n}") for n in (0, 1)]
    for lib, commands in commands_of(runner, "export"):
        number = int(lib[-1])
        files = [runner.libraries.state(lib)["photos"][c["params"]["ids"][0]] for c in commands]
        assert files == [f.file for f in frames if f.position % 2 == number]
    # a library is made once: write-back off and confirmed, frames imported and reset, no more
    state = runner.libraries.state(libraries[0])
    assert state["autowrite"] is False
    commands = [a[4] for a in runner.all_calls if a[3] == proj / "cache" / "render-library-0"]
    assert commands.count("library.import") == 1
    assert commands.index("library.xmpPreferences") < commands.index("library.import")
    assert commands.index("library.import") < commands.index("develop.reset")


def test_two_passes_three_lines_then_one_line_per_frame(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    runner = LibraryRunner()
    render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    order = [cmds[0]["command"] for _, cmds in runner.libraries.scripts]
    assert order.count("library.select") == 2 and order.count("app.export") == 2
    assert order.index("app.export") > max(
        i for i, name in enumerate(order) if name == "library.select"
    )  # no export before both libraries wrote and checked
    by_file = {f.file: f for f in frames}
    for lib, commands in commands_of(runner, "write"):
        assert [c["command"] for c in commands[:3]] == [
            "library.select",
            "develop.merge",
            "develop.get",
        ]
        assert len(commands) == 3 * (N // 2)
        photos = runner.libraries.state(lib)["photos"]
        for i in range(0, len(commands), 3):
            file = photos[commands[i]["params"]["ids"][0]]
            assert commands[i + 1]["params"] == {"settings": by_file[file].params}
    for _, commands in commands_of(runner, "export"):
        assert all(len(c["params"]["ids"]) == 1 for c in commands)
        assert {c["params"]["longEdge"] for c in commands} == {960}
        assert {c["params"]["quality"] for c in commands} == {90}
    assert runner.libraries.environments == [{"LIGHTCRAFT_PROFILE": "1"}] * 2
    assert not [a for a in runner.all_calls if a[1] == "render"]  # no `render` call
    assert all("--library" in a for a in runner.all_calls)  # LC-AC11, new form


def test_scripts_live_in_the_project_folder_and_are_removed(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    seen = []

    def hook(args, cancelled):
        seen.append(Path(args[5]))

    runner = LibraryRunner(hook=hook)
    render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    assert seen and all(p.parent == proj / "cache" for p in seen)
    assert not list(proj.rglob("*.jsonl"))


def test_a_read_back_that_differs_stops_the_batch_before_any_export(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    runner = LibraryRunner()
    target = frames[3]

    def tamper(file, settings):
        if file == target.file:
            settings["light"]["exposure"] += 0.001
        return settings

    runner.libraries.tamper = tamper
    with pytest.raises(ReadBackMismatch) as error:
        render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    text = str(error.value)
    assert f"第 {target.position} 帧" in text and target.file in text and "light.exposure" in text
    assert commands_of(runner, "export") == []
    assert not list((proj / "render").glob("*"))


def test_a_library_open_elsewhere_fails_naming_it_and_the_program(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    runner = LibraryRunner()
    runner.libraries.busy = "render-library-1"
    with pytest.raises(LibraryBusyError) as error:
        render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    text = str(error.value)
    assert str(proj / "cache" / "render-library-1") in text
    assert "lightcraft-cli 0.23.0 (process 54496 on this computer)" in text
    assert "请先关掉 LightCraft" not in text  # only the key frame library says so


def exported_files(runner):
    return sorted(e["file"] for e in runner.libraries.exports)


def test_resume_skips_what_is_done_and_renders_what_changed(env):  # noqa: F811
    footage, proj = env
    project, names, lum, exp = make_project(footage, n=N)
    from lapse.render import build_frames

    frames = build_frames(proj, project, names, lum, exp, runner=LibraryRunner())
    first = LibraryRunner()
    render_frames(proj, project, frames, size=960, quality=90, runner=first, version="0.23.0")
    assert len(first.calls) == N
    again = LibraryRunner()
    render_frames(proj, project, frames, size=960, quality=90, runner=again, version="0.23.0")
    assert again.libraries.scripts == []  # no export, not even a write pass
    # one frame's settings change: that frame only
    project.keyframes[names[N - 1]] = make_params(3.0)
    changed = build_frames(proj, project, names, lum, exp, runner=LibraryRunner())
    differing = {a.file for a, b in zip(frames, changed, strict=True) if a.params != b.params}
    third = LibraryRunner()
    third.libraries.libraries = first.libraries.libraries  # the same libraries on disk
    render_frames(proj, project, changed, size=960, quality=90, runner=third, version="0.23.0")
    assert set(exported_files(third)) == differing
    # a frame already in its library is not imported again
    assert not [a for a in third.all_calls if a[4:5] == ["library.import"]]
    # another size, quality or LightCraft version (or lens count): everything again
    for options in (
        {"size": 1920, "quality": 90, "version": "0.23.0"},
        {"size": 1920, "quality": 80, "version": "0.23.0"},
        {"size": 1920, "quality": 80, "version": "0.24.0"},
        {"size": 1920, "quality": 80, "version": "0.24.0 lenses=7"},
    ):
        runner = LibraryRunner()
        render_frames(proj, project, changed, runner=runner, **options)
        assert len(runner.calls) == N


def test_cancel_ends_the_process_keeps_finished_frames_and_resume_does_the_rest(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    flag = threading.Event()
    count = [0]
    lock = threading.Lock()

    def hook(args, cancelled):
        with lock:
            count[0] += 1
            nth = count[0]
        if nth == 4:  # the third export of this stand-in's two scripts, cut off by the cancel
            flag.set()
            raise guard.RunCancelled("cancelled")

    first = LibraryRunner(hook=hook)
    with pytest.raises(guard.RunCancelled):
        render_frames(
            proj, project, frames, size=960, quality=90, cancelled=flag.is_set, runner=first
        )
    done = sorted(p.name for p in (proj / "render").glob("*.jpg"))
    assert 0 < len(done) < N
    assert sorted(p.stem + ".jpg" for p in (proj / "render").glob("*.stamp")) == done
    assert first.running == 0 and not list(proj.rglob("*.jsonl"))
    rest = LibraryRunner()
    render_frames(proj, project, frames, size=960, quality=90, runner=rest)
    assert len(rest.calls) == N - len(done)
    assert len(list((proj / "render").glob("*.jpg"))) == N


def test_progress_follows_the_streamed_result_lines(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    events = []
    seen_at_export = []

    def hook(args, cancelled):
        seen_at_export.append(len(events))

    runner = LibraryRunner(hook=hook)
    render_frames(
        proj,
        project,
        frames,
        size=960,
        quality=90,
        runner=runner,
        progress=lambda done, total: events.append((done, total)),
    )
    assert events[0] == (0, N) and events[-1] == (N, N)
    assert [done for done, _ in events] == list(range(N + 1))
    # a frame is counted when its result line is out, before the next export starts
    assert seen_at_export == sorted(seen_at_export) and seen_at_export[1] >= 1


def test_a_failed_export_removes_the_frames_without_a_success_line(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    runner = LibraryRunner()
    runner.libraries.fail_export = lambda out: out.stem == frames[2].file.rsplit(".", 1)[0]
    with pytest.raises(LightCraftRenderError, match=frames[2].file):
        render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    stamps = {p.stem for p in (proj / "render").glob("*.stamp")}
    images = {p.stem for p in (proj / "render").glob("*.jpg")}
    assert stamps == images and Path(frames[2].file).stem not in images


def test_the_json_of_the_settings_file_is_what_the_script_wrote(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=2)
    runner = LibraryRunner()
    render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    for frame in frames:
        written = json.loads(
            (proj / "settings" / f"{Path(frame.file).stem}.json").read_text("utf-8")
        )
        assert written == frame.params


def test_the_key_frame_library_open_in_lightcraft_says_to_close_it(monkeypatch, tmp_path):
    import subprocess

    from lapse.lightcraft import read_back

    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", "/opt/lightcraft/lightcraft-cli")
    library = tmp_path / "lightcraft-library"
    message = (
        f"lightcraft-cli: {library}: This library is already open in lightcraft-gui 0.23.0 "
        "(process 777 on this computer). Close it there first.\n"
    )

    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, b"", message.encode())

    with pytest.raises(LibraryBusyError) as error:
        read_back(library, ["A.ARW"], tmp_path, runner=runner)
    text = str(error.value)
    assert str(library) in text and "lightcraft-gui 0.23.0 (process 777 on this computer)" in text
    assert "请先关掉 LightCraft" in text


def test_every_exported_path_is_declared_to_the_guard_as_an_output(env):  # noqa: F811
    _, proj = env
    project, frames = build(env, n=N)
    runner = LibraryRunner()
    render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    paths = {Path(c["params"]["path"]) for _, cmds in commands_of(runner, "export") for c in cmds}
    assert len(paths) == N
    exports = [
        (args, kwargs)
        for args, kwargs in runner.runs
        if kwargs["outputs"] and len(kwargs["outputs"]) > 1
    ]
    declared = {Path(o) for _, kwargs in exports for o in kwargs["outputs"]}
    assert paths <= declared


def test_an_export_path_in_the_photo_folder_is_refused_before_lightcraft_starts(env):  # noqa: F811
    from lapse.render_library import Job, RenderBatch

    footage, proj = env
    project, frames = build(env, n=2)
    (proj / "cache").mkdir(exist_ok=True)
    runner = LibraryRunner()
    jobs = [
        Job(frame, footage / f"{n}.jpg", proj / f"{n}.stamp", "size=960 quality=90")
        for n, frame in enumerate(frames)
    ]
    batch = RenderBatch(
        proj,
        footage,
        project.clip_range[0],
        jobs,
        size=960,
        quality=90,
        cancelled=lambda: False,
        runner=runner,
        disk_usage=lambda path: None,
        progress=None,
        full=lambda needed: RuntimeError("full"),
    )
    with pytest.raises(guard.FootageWriteError):
        batch.run()
    assert runner.libraries.exports == [] and not list(footage.glob("*.jpg"))
    assert commands_of(runner, "export") == []
