# ruff: noqa: F811
"""KF-AC8, LC-AC13: the user's grading is never dropped or replaced by the camera default without a
word. The window and `lapse run` with the stand-ins of tests/test_lc_base_end_to_end.py; the
stand-in library also keeps the stars and the gradings, and `edit` is what the user does in
LightCraft before closing it."""

import copy
import csv
import itertools
import json
import subprocess
from pathlib import Path

import pytest

import lapse.__main__ as entry
from lapse import guard
from lapse.core.project import Project
from lapse.core.workflow import Change, Status, Workflow
from lapse.i18n import t
from lapse.project import open_project
from tests.lc_libraries import catalog_answer, is_render_library
from tests.test_lc_base_end_to_end import (  # noqa: F401
    FIRST,
    LibraryRig,
    UiSession,
    _reset_guard,
    lib_rig,
)
from tests.test_run import BASE, FOLDER_FRAMES, go

LAST = FOLDER_FRAMES - 1
MIDDLE = 17
UNREAD = "LightCraft 打开过，还没有读回"
NOT_GRADED = "关键帧没有调色"


def name(frame):
    return f"DSC{frame:04d}.ARW"


@pytest.fixture
def library(lib_rig, monkeypatch):
    """`lib_rig` with stars and gradings by file name; `edit` maps a file name to its exposure."""
    lib_rig.stars, lib_rig.edit, lib_rig.xmp_rated = {}, {}, set()
    lib_rig.view = "all"  # `library.source` of the user in LightCraft
    plain, run = LibraryRig.__call__, guard.run

    def call(self, args, *, outputs, cwd, cancelled=None, **extra):
        command = args[4] if args[1] == "run" and len(args) > 4 else None  # not `--demo X`
        if command is not None and (
            is_render_library(args) or Path(str(args[3])).name == "lightcraft-migrate-tmp"
        ):
            command = None  # the render libraries and the temporary one answer for themselves
        held = self.libraries.get("project", {})
        if command == "photo.rate":
            asked = json.loads(args[5])
            self.stars |= dict.fromkeys(asked["ids"], asked["rating"])
        if command == "catalog.query":
            photos = [
                {"id": i, "fileName": n, "rating": self.stars.get(i, 0)}
                for n, (i, _) in held.items()
            ]
            params = json.loads(args[5]) if len(args) > 5 else {}
            answer = catalog_answer(photos, params, lib_rig.view)
            out = json.dumps({"ok": True, "result": answer}) + "\n"
            return subprocess.CompletedProcess(args, 0, out.encode(), b"")
        answered = plain(self, args, outputs=outputs, cwd=cwd, cancelled=cancelled, **extra)
        if (
            command == "library.import"
            and self.kind(args[3]) == "project"
            and not answered.returncode
        ):
            # an `.xmp` next to the photo has `xmp:Rating="4"` from other software: the import reads
            # it into the library, `develop.reset` does not clear it, `photo.rate` does
            held = self.libraries.get("project", {})  # as the import left it
            wanted = {held_id for file, (held_id, _) in held.items() if file in lib_rig.xmp_rated}
            imported = json.loads(answered.stdout.decode())["result"]["imported"]
            lib_rig.stars |= dict.fromkeys(wanted & set(imported), 4)
        return answered

    def opened(args, **kwargs):
        if Path(args[0]).name == "lightcraft-app":
            for file, exposure in lib_rig.edit.items():
                grade(lib_rig, file, exposure)
        return run(args, **kwargs)

    monkeypatch.setattr(LibraryRig, "__call__", call)
    monkeypatch.setattr(guard, "run", opened)
    return lib_rig


def grade(rig, file, exposure):
    """The photo is in the library with this exposure; imported here when it was not."""
    held = rig.libraries.setdefault("project", {})
    held.setdefault(file, (len(held) + 1, "default"))
    params = copy.deepcopy(BASE)
    params["light"]["exposure"] = exposure
    rig.gradings[held[file][0]] = params


@pytest.fixture
def window(library, tmp_path):
    """A window with key frames on the first and last photo, both graded +2, steps 3 to 5 done."""
    window = UiSession(tmp_path)
    session = window.session
    assert session.create(library.footage, library.project_dir)
    window.press(1)
    assert session.set_clip_ends(0, LAST) and session.set_level_enabled(False)
    for frame in (0, LAST):
        assert session.set_frame(frame) and session.add_key()
    library.edit = {name(0): 2.0, name(LAST): 2.0}
    for step in (3, 4, 5):
        window.press(step)
    yield window
    window.close()


def exposures(project_dir):
    with (project_dir / "frames.csv").open(encoding="utf-8", newline="") as file:
        return [float(row["exposure"]) for row in csv.DictReader(file)]


def rendered(project_dir):
    """The exposures of the settings the last render used."""
    files = sorted((project_dir / "settings").glob("*.json"))
    return [json.loads(f.read_text(encoding="utf-8"))["light"]["exposure"] for f in files]


def stale(session):
    return [step for step in range(1, 8) if session.project.workflow.is_stale(step)]


def stale_on_disk(project_dir):
    workflow = open_project(project_dir).project.workflow
    return [step for step in range(1, 8) if workflow.is_stale(step)]


def export(window, tmp_path):
    session = window.session
    assert session.set_export_output(str(tmp_path / "x.mp4"))
    started = session.start_export()
    while session.running is not None:
        window.dispatcher.drain()
    return started


def test_a_key_frame_added_after_grading_changes_nothing_until_it_is_graded(
    library, window, tmp_path
):
    """KF-AC8 in the window, with the export that runs steps 4 and 5 first."""
    session, folder = window.session, library.project_dir
    base = BASE["light"]["exposure"]
    before = exposures(folder)
    assert set(before) == {2.0} and base != 2.0
    assert session.set_frame(MIDDLE) and session.add_key()
    assert export(window, tmp_path) and session.export_result["kind"] == "done"
    assert exposures(folder) == before and rendered(folder) == before
    assert session.notice["title"] == NOT_GRADED  # still there after steps 5 and 7
    assert name(MIDDLE) in session.notice["text"] and "步骤 3" in session.notice["text"]
    assert name(0) not in session.notice["text"]
    window.press(3)  # opened in LightCraft and left as it is: that is a grading too
    window.press(4)
    assert session.notice is None
    after = exposures(folder)
    assert after[MIDDLE] == base and after[0] == after[LAST] == 2.0
    assert base < after[MIDDLE // 2] < 2.0
    assert 5 in stale(session)


def test_lapse_run_leaves_out_a_key_frame_that_was_never_graded(library, window, tmp_path, capsys):
    """KF-AC8 for the command line: one line after step 4 and the summary's `keyframes_note`."""
    session, folder = window.session, library.project_dir
    before = exposures(folder)
    assert session.set_frame(MIDDLE) and session.add_key()
    session.close()
    capsys.readouterr()
    assert go(library, tmp_path, "--to", "5", project=folder) == 0
    lines = capsys.readouterr().out.splitlines()
    note = t("run.keys_ungraded.one", names=name(MIDDLE))
    assert (
        lines[next(i for i, x in enumerate(lines) if x.startswith("步骤 4/7") and "完成" in x) + 1]
        == note
    )
    assert exposures(folder) == before and rendered(folder) == before
    assert library.result.keyframes_note == note
    # steps 5 to 7 build the same frames again, and `--from 4` leaves it out too
    assert go(library, tmp_path, "--from", "4", "--to", "5", "--json", project=folder) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["keyframes_note"] == note
    assert exposures(folder) == before and rendered(folder) == before


def test_a_run_with_no_graded_key_frame_stays_as_it_was(library, tmp_path, capsys):
    """KF-AC8: the first photo is in the library for the camera defaults only; that is no grading,
    so the suggested key frames all take part with the camera default and none is named."""
    folder = tmp_path / "proj"
    assert go(library, tmp_path, "--range", f"0,{LAST}", "--to", "4") == 0
    assert FIRST in library.libraries["project"]
    assert "没有参与过渡" not in capsys.readouterr().out
    assert library.result.keyframes_note == t("run.keys_none_graded")
    project = open_project(folder).project
    assert FIRST in project.keyframes and len(project.keyframes) > 1
    assert all(params == BASE for params in project.keyframes.values())
    grade(library, name(LAST), 2.0)  # now one is graded: the first one is left out
    assert go(library, tmp_path, "--to", "4", "--level", "0") == 0
    assert set(exposures(folder)) == {2.0}
    assert FIRST in library.result.keyframes_note


@pytest.mark.parametrize("read_before", [True, False])
def test_lapse_run_says_that_every_graded_key_frame_is_out_of_the_range(
    library, tmp_path, capsys, read_before
):
    """KF-R3, KF-AC8: the count does not hide it, with the grading read back before or not."""
    folder = tmp_path / "proj"
    assert go(library, tmp_path, "--range", f"0,{LAST}", "--to", "3") == 0
    for file in open_project(folder).project.keyframes:
        grade(library, file, 2.0)
        library.stars[library.libraries["project"][file][0]] = 4
    at = sorted(int(file[3:7]) for file in open_project(folder).project.keyframes)
    count = len(at)
    if read_before:
        assert go(library, tmp_path, "--to", "4", "--level", "0") == 0
        assert set(exposures(folder)) == {2.0} and library.result.keyframes_note is None
    capsys.readouterr()
    _, first, last = max((b - a, a + 1, b - 1) for a, b in itertools.pairwise(at))
    assert go(library, tmp_path, "--range", f"{first},{last}", "--to", "4", "--level", "0") == 0
    out = capsys.readouterr().out
    assert set(exposures(folder)) == {BASE["light"]["exposure"]}
    note = library.result.keyframes_note
    assert note in out.splitlines() and name(LAST) in note and "剪辑范围外" in note
    assert f"保留已有 0 个，范围外 {count} 个" in out
    assert f"关键帧: 0 个 ()，范围外 {count} 个" in out
    assert len(library.result.keyframes_outside) == count


def test_the_window_treats_a_range_without_a_key_frame_as_no_key_frames(library, window, tmp_path):
    """KF-AC8, UI-R24 item 6: steps 3 and 4 and an export that needs step 4 do not start; the way
    out is offered and the graded key frames outside are kept."""
    session, folder = window.session, library.project_dir
    assert session.set_clip_ends(1, LAST - 1)
    for step in (3, 4):
        assert not session.run_step(step)
        assert session.notice["text"] == t("notice.no_keys.outside")
    assert not export(window, tmp_path)
    assert session.export_result == {"kind": "failed", "text": t("notice.no_keys.outside")}
    assert exposures(folder) == [2.0] * FOLDER_FRAMES
    graded = copy.deepcopy(session.project.keyframes)
    assert session.adopt_suggested_keyframes()
    keys = session.project.keyframes
    assert {n: keys[n] for n in graded} == graded and {name(1), name(LAST - 1)} <= keys.keys()
    window.press(4)  # adopted but not graded: the camera default, and it is said
    assert set(exposures(folder)) == {BASE["light"]["exposure"]}
    assert session.notice["title"] == NOT_GRADED and name(LAST) in session.notice["text"]
    assert not session.adopt_suggested_keyframes()


def test_grading_again_makes_the_finished_steps_stale_and_the_export_reads_it(
    library, window, tmp_path, capsys
):
    """LC-AC13, WF-R3: nothing uses the old grading after step 3 without a word."""
    session, folder = window.session, library.project_dir
    assert export(window, tmp_path) and stale(session) == []
    library.edit = {name(0): 3.0, name(LAST): 3.0}
    window.press(3)
    assert stale(session) == [4, 5, 7] and session.project.workflow.status(3) is Status.DONE
    state = session.state(session.lightcraft())
    assert UNREAD in state["steps"][3]["tip"]
    for first, said in ((7, "步骤 4 读回并过渡 已过期"), (4, t("run.grading_unread"))):
        assert (
            go(library, tmp_path, "--from", str(first), "--deflicker", "off", project=folder) == 2
        )
        assert said in capsys.readouterr().err
    assert export(window, tmp_path) and session.export_result["kind"] == "done"
    assert set(rendered(folder)) == {3.0} and stale(session) == []


def test_step_three_without_a_change_gives_the_later_steps_back(library, window, tmp_path):
    """WF-R2: the read-back finds the same grading, so the previews are not made again."""
    session = window.session
    window.press(3)
    assert stale(session) == [4, 5]
    window.press(4)
    assert stale(session) == []


def test_the_same_key_frames_again_make_every_step_valid_again(library, window, tmp_path):
    """WF-R2, KF-AC6: what counts is the set of key frames and their grading, not that a key was
    touched: added and removed, removed and added again, also after a restart and after steps 4
    and 5 were run with another set in between."""
    session, folder = window.session, library.project_dir
    library.edit = {name(0): 3.0, name(LAST): 3.0}  # graded a second time before the steps ran
    for step in (3, 4, 5, 6):
        window.press(step)
    assert export(window, tmp_path) and stale(session) == []
    for frame, first, then in (
        (MIDDLE, session.add_key, session.remove_key),
        (0, session.remove_key, session.add_key),
    ):
        assert session.set_frame(frame) and first()
        assert stale(session) == [4, 5, 6, 7]
        assert then()
        assert stale(session) == [] == stale_on_disk(folder)
    # the added one is graded and the transition made with it, and it is removed again
    assert session.set_frame(MIDDLE) and session.add_key()
    library.edit = {name(MIDDLE): 1.0}
    window.press(3)
    window.press(4)
    assert session.set_frame(MIDDLE) and session.remove_key()
    assert 4 in stale(session)
    window.press(4)
    assert set(exposures(folder)) == {3.0}
    assert stale(session) == [7]  # its export was made from an earlier run of step 4
    assert session.project.workflow.stale_causes(6) == []


def test_a_project_saved_before_compares_the_key_frames_and_not_their_old_grading():
    """The record of an older project holds the gradings of the time it was written."""
    workflow = Workflow()
    workflow.inputs[Change.KEYFRAMES] = {"a": {"x": 1}, "b": {"x": 1}}
    workflow.complete(4)
    workflow.set_input(Change.KEYFRAMES, {"b": {"x": 2}, "a": {"x": 2}})
    assert workflow.stale_causes(4) == []
    workflow.set_input(Change.KEYFRAMES, {"a": {"x": 2}, "b": {"x": 2}, "c": {}})
    assert workflow.stale_causes(4) == [Change.KEYFRAMES]


def test_step_four_before_lightcraft_was_open_says_that_nothing_is_graded(
    library, tmp_path, capsys
):
    """KF-AC8: it is allowed, and the user learns why the film has no grading and where to do it."""
    window = UiSession(tmp_path)
    session = window.session
    try:
        assert session.create(library.footage, library.project_dir)
        window.press(1)
        assert session.set_clip_ends(0, LAST)
        for frame in (0, LAST):
            assert session.set_frame(frame) and session.add_key()
        window.press(4)
        assert session.project.workflow.status(4) is Status.DONE
        assert session.notice["title"] == NOT_GRADED
        assert session.notice["text"] == t("run.keys_none_graded")
        session.close()
        capsys.readouterr()
        assert go(library, tmp_path, "--to", "4", project=library.project_dir) == 0
        assert t("run.keys_none_graded") in capsys.readouterr().out.splitlines()
        assert session.load_folder(library.footage)
        library.edit = {}  # opened and left as it is: the user has seen them there
        window.press(3)
        window.press(4)
        assert session.notice is None
    finally:
        window.close()


def test_a_cancelled_read_back_keeps_the_mark():
    """The first part of step 4 did not end: `--from 4` still names step 3."""
    workflow = Workflow()
    for step in (1, 2, 3, 4, 5):
        workflow.complete(step)
    workflow.outdate_after(3)
    workflow.reset_to_available(4)
    assert workflow.unread_grading() and workflow.upstream_causes(5) == [3, 4]
    workflow.complete(3)
    assert not workflow.unread_grading() and workflow.upstream_causes(5) == [4]
    assert Project(Path("x")).workflow.unread_grading() is False


def test_status_after_step_three_says_stale(library, window, capsys):
    window.press(3)
    window.session.close()
    capsys.readouterr()
    assert entry.main(["status", str(library.footage), "--json"]) == 0
    states = [s["state_code"] for s in json.loads(capsys.readouterr().out)["steps"]]
    assert states == ["done", "done", "done", "stale", "stale", "not_run", "not_run"]


# --- a star rating the import read from the photo's `.xmp` is not "opened in step 3" -------------


def test_a_rating_in_the_xmp_of_the_first_frame_does_not_make_it_graded(library, tmp_path, capsys):
    """KF-AC8, KF-R6, LC-R11: new project, nothing graded, the first photo's `.xmp` has 4 stars.
    `develop.reset` leaves the rating, so the import clears it (`photo.rate` 0): the first frame
    is not "opened", is not reported as having lost the profile, and every frame is the default."""
    library.xmp_rated = {FIRST}
    folder = tmp_path / "proj"
    assert go(library, tmp_path, "--range", f"0,{LAST}", "--to", "4", "--level", "0") == 0
    out = capsys.readouterr().out
    assert library.result.look_overridden == []
    assert "不是 Lapse 的固定配置" not in out and "没有参与过渡" not in out
    assert library.result.keyframes_note == t("run.keys_none_graded")
    project = open_project(folder).project
    assert FIRST in project.keyframes and len(project.keyframes) > 1
    assert all(params == BASE for params in project.keyframes.values())
    assert set(exposures(folder)) == {BASE["light"]["exposure"]}
    first = library.libraries["project"][FIRST][0]
    assert library.stars.get(first, 0) == 0


def test_a_rated_first_frame_is_left_out_when_only_a_later_key_frame_is_graded(library, tmp_path):
    library.xmp_rated = {FIRST}
    folder = tmp_path / "proj"
    assert go(library, tmp_path, "--range", f"0,{LAST}", "--to", "3") == 0
    grade(library, name(LAST), 2.0)
    library.stars[library.libraries["project"][name(LAST)][0]] = 4  # step 3 of the window rates it
    assert go(library, tmp_path, "--to", "4", "--level", "0") == 0
    assert open_project(folder).project.keyframes[FIRST] == {}
    assert set(exposures(folder)) == {2.0}
    assert FIRST in library.result.keyframes_note
    assert FIRST not in library.result.look_overridden  # it never had the profile taken away


def test_the_first_frame_gets_the_fixed_profile_when_step_3_opens_it_and_a_reset_is_reported(
    library, window, tmp_path
):
    """LC-R18: the window's step 3 opens the first photo as a key frame: it is a duplicate of the
    import that made the camera defaults, and still gets the profile (`reapply`). A Reset in
    LightCraft afterwards is reported, as now: by then it has a star."""
    session, folder = window.session, library.project_dir
    first = library.libraries["project"][FIRST][0]
    assert library.stars[first] == 4  # rated when it was opened
    merges = [(a, c) for a, c in library.calls if len(a) > 5 and a[4] == "develop.merge"]
    profiled = [a for a, _ in merges if "profile" in json.loads(a[5])["settings"]]
    selects = [
        json.loads(a[5])["ids"] for a, _ in library.calls if len(a) > 5 and a[4] == "library.select"
    ]
    assert profiled and [first] in selects
    session.close()
    library.gradings[first] = copy.deepcopy(BASE)  # LightCraft's Reset: the default profile
    assert go(library, tmp_path, "--from", "3", "--to", "3", project=folder) == 0
    assert FIRST in library.result.look_overridden


def test_a_step_that_fails_fails_the_press_with_its_error_unless_the_test_expects_it(
    library, window, monkeypatch
):
    window.press(3)

    def held(*args, **kwargs):
        raise PermissionError("held by another process")

    monkeypatch.setattr("lapse.headless.build_frames", held)
    with pytest.raises(AssertionError, match="step 4 failed.*held by another process"):
        window.press(4)
    window.press(4, fails=True)
