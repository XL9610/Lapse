"""Issue #204: the sequences the defect lived in, end to end through `Session` and `lapse run`,
with the stand-ins of tests/test_run.py (EXIF, decoder, `lightcraft-cli`) and a library that keeps
which frames it holds."""

import json
import subprocess
import time
from pathlib import Path

import pytest
from test_run import BASE, FOLDER_FRAMES, Rig, go, listing, outside_lapse

import lapse.__main__ as entry
from lapse import guard, headless, ui_session
from lapse.core.workflow import Change, Status
from lapse.i18n import t
from lapse.lightcraft import LightCraftConfig
from lapse.project import open_project, save
from lapse.tasks import QueueDispatcher, TaskScheduler
from lapse.ui_session import Session
from tests.lc_info import info_reply
from tests.lc_libraries import is_render_library

FIRST = "DSC0000.ARW"
GRADED = "graded"
NONE_GRADED = t("run.keys_none_graded")  # `catalog.query` of the stand-in lists no photo


class LibraryRig(Rig):
    """`Rig` whose `library.import` keeps what each library holds, by file name and library kind."""

    def __init__(self, footage):
        super().__init__(footage)
        self.libraries: dict[str, dict[str, tuple[int, str]]] = {}
        self.cli_calls: list[tuple[str, str]] = []

    @staticmethod
    def kind(library):
        return "tmp" if Path(library).name == "lightcraft-base-tmp" else "project"

    def seed_bad_state(self, project_dir):
        """The first frame is in the project library, graded by the user; no base.json."""
        library = project_dir / "lightcraft-library"
        library.mkdir(parents=True)
        (library / "library.sqlite").write_bytes(b"db")
        self.libraries["project"] = {FIRST: (1, GRADED)}

    def __call__(self, args, *, outputs, cwd, cancelled=None, **extra):
        if info_reply(args) is not None:
            return info_reply(args)
        if is_render_library(args):  # the render libraries are the base `Rig`'s
            return super().__call__(args, outputs=outputs, cwd=cwd, cancelled=cancelled, **extra)
        if args[1] == "run" and Path(str(args[3])).name == "lightcraft-migrate-tmp":
            return super().__call__(args, outputs=outputs, cwd=cwd, cancelled=cancelled, **extra)
        if args[1] == "run":
            kind = self.kind(args[3])
            command = args[4]
            self.cli_calls.append((kind, command))
            if command == "library.import":
                held = self.libraries.setdefault(kind, {})
                result = {"imported": [], "duplicates": [], "failed": [], "scanned": 1}
                for path in json.loads(args[5])["paths"]:
                    name = Path(path).name
                    if name in held:
                        result["duplicates"].append(
                            {"existing": held[name][0], "path": path, "reason": "path"}
                        )
                    else:
                        held[name] = (len(held) + 1, "default")
                        result["imported"].append(held[name][0])
                library = Path(args[3])
                library.mkdir(parents=True, exist_ok=True)
                (library / "library.sqlite").write_bytes(b"db")
                result["sidecars"] = 0
                self.calls.append((list(args), Path(cwd)))
                stdout = (json.dumps({"ok": True, "result": result}) + "\n").encode()
                return subprocess.CompletedProcess(args, 0, stdout, b"")
        return super().__call__(args, outputs=outputs, cwd=cwd, cancelled=cancelled, **extra)


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def lib_rig(tmp_path, monkeypatch):
    footage = tmp_path / "footage"
    footage.mkdir()
    for i in range(FOLDER_FRAMES):
        (footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(tmp_path / "lightcraft-app"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.delenv("LAPSE_FFMPEG", raising=False)
    monkeypatch.setenv("LAPSE_PHOTOS_DIR", str(tmp_path))
    stand_in = LibraryRig(footage)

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
    monkeypatch.setattr(ui_session, "run_headless", run_with_stand_ins)
    monkeypatch.setattr(ui_session, "read_tags", stand_in.reader)
    monkeypatch.setattr(ui_session.guard, "run", stand_in_run(stand_in))
    stand_in.project_dir = footage / ".lapse"
    yield stand_in


def stand_in_run(stand_in):
    def run(args, *, outputs=(), cwd=None, cancelled=None, **extra):
        if Path(args[0]).name == "lightcraft-app":
            stand_in.cli_calls.append(("app", "launch"))
            return subprocess.CompletedProcess(args, 0, b"", b"")
        return stand_in(args, outputs=outputs, cwd=cwd, cancelled=cancelled, **extra)

    return run


class UiSession:
    """A `Session` on a thread-free scheduler; `press` is the page's key for a step."""

    def __init__(self, tmp_path):
        config = LightCraftConfig(cli=tmp_path / "lightcraft-cli", app=None, missing=())
        self.dispatcher = QueueDispatcher()
        self.scheduler = TaskScheduler(self.dispatcher)
        self.session = Session(
            tmp_path / "recent.json", self.scheduler, ui_session.run_job, lambda: config
        )

    def press(self, step, fails=False):
        """Press the key of ``step`` and wait. A step that ends failed fails the test at once with
        the step's own error text (it would otherwise show later, in a stale list); ``fails``
        says that the test expects the failure."""
        errors = []
        real = ui_session.failure_notice

        def noted(error, *args, **kwargs):
            errors.append(error)
            return real(error, *args, **kwargs)

        ui_session.failure_notice = noted
        try:
            assert self.session.run_step(step)
            deadline = time.monotonic() + 30
            while self.session.running is not None and time.monotonic() < deadline:
                self.dispatcher.drain()
                time.sleep(0.01)
            self.dispatcher.drain()
        finally:
            ui_session.failure_notice = real
        assert self.session.running is None
        if errors and not fails:
            raise AssertionError(f"step {step} failed: {errors[0]!r}") from errors[0]
        assert bool(errors) or not fails, f"step {step} was expected to fail"

    def close(self):
        self.session.close()
        self.scheduler.shutdown()


@pytest.fixture
def ui(tmp_path, lib_rig):
    session = UiSession(tmp_path)
    assert session.session.create(lib_rig.footage, lib_rig.project_dir)
    session.press(1)
    keep_first_frame_as_a_keyframe(session.session)
    yield session
    session.close()


def keep_first_frame_as_a_keyframe(session):
    """The first frame is a key frame and inside the clip range, as in the original defect."""
    project = session.project
    project.workflow.adopt_unrecorded(Change.KEYFRAMES, project.keyframes)
    project.workflow.adopt_unrecorded(Change.CLIP_RANGE, project.clip_range)
    project.keyframes = {FIRST: {}, **project.keyframes}
    project.clip_range = (0, FOLDER_FRAMES - 1)
    project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
    project.workflow.set_input(Change.CLIP_RANGE, project.clip_range)
    save(session.project_dir, project)


def base_json(project_dir):
    return json.loads((project_dir / "base.json").read_text(encoding="utf-8"))


def test_ui_step_three_then_step_four_on_a_fresh_project(lib_rig, ui):
    """The original defect: step 3 imported the first frame, step 4 then saw a duplicate."""
    project_dir = lib_rig.project_dir
    before = outside_lapse(listing(lib_rig.footage))
    ui.press(3)
    assert ui.session.notice is None
    assert base_json(project_dir) == BASE
    ui.press(4)
    assert ui.session.notice["text"] == NONE_GRADED
    status = open_project(project_dir).project.workflow.status
    assert status(3) is Status.DONE and status(4) is Status.DONE
    assert base_json(project_dir) == BASE
    assert not (project_dir / "lightcraft-base-tmp").exists()
    assert lib_rig.libraries["project"][FIRST][0] == 1
    assert "tmp" not in lib_rig.libraries
    assert outside_lapse(listing(lib_rig.footage)) == before


def test_ui_step_four_recovers_a_project_in_the_bad_state(lib_rig, ui):
    project_dir = lib_rig.project_dir
    lib_rig.seed_bad_state(project_dir)
    before = outside_lapse(listing(lib_rig.footage))
    assert not (project_dir / "base.json").exists()
    ui.press(4)
    assert ui.session.notice["text"] == NONE_GRADED
    assert base_json(project_dir) == BASE
    assert open_project(project_dir).project.workflow.status(4) is Status.DONE
    assert lib_rig.libraries["project"] == {FIRST: (1, GRADED)}
    assert [c for c in lib_rig.cli_calls if c[0] == "project"].count(
        ("project", "develop.get")
    ) == 0
    assert not (project_dir / "lightcraft-base-tmp").exists()
    assert outside_lapse(listing(lib_rig.footage)) == before


@pytest.mark.parametrize("steps", [("4", "4"), ("5", "5")])
def test_a_later_step_makes_an_unreadable_base_json_again(lib_rig, tmp_path, steps):
    project_dir = tmp_path / "proj"
    assert go(lib_rig, tmp_path, "--to", "4", project=project_dir) == 0
    (project_dir / "base.json").write_bytes(bytes(400))
    assert go(lib_rig, tmp_path, "--from", steps[0], "--to", steps[1], project=project_dir) == 0
    assert base_json(project_dir) == BASE
    assert not (project_dir / "lightcraft-base-tmp").exists()


def test_lapse_run_recovers_a_project_in_the_bad_state(lib_rig, tmp_path):
    project_dir = tmp_path / "proj"
    lib_rig.seed_bad_state(project_dir)
    before = listing(lib_rig.footage)
    assert go(lib_rig, tmp_path, project=project_dir) == 0
    assert base_json(project_dir) == BASE
    assert lib_rig.libraries["project"][FIRST] == (1, GRADED)
    assert not (project_dir / "lightcraft-base-tmp").exists()
    assert listing(lib_rig.footage) == before
