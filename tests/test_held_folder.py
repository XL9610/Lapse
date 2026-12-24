"""PRJ-R7, UI-R11, #223: a folder held by another live process is shown read-only. Nothing is
created, changed or deleted under the photo folder, the holder's lock stays as it was, this
process takes no lock and the decoder is never called. The holder is a real child process."""

import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager

import pytest

from lapse import guard, lock, step1, ui_session
from lapse.core.workflow import Status
from lapse.project import PROJECT_FILE, read_project
from lapse.sequence_cache import cache_stamps
from lapse.ui_session import BROWSE_ONLY_NOTICE
from tests.test_load_folder import CONFIG, Rig, done_folder, make_folder, mark_done, put

NAMES = {"ui": "界面", "cli": "命令行", "mcp": "MCP 服务"}


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def rig(tmp_path):
    rig = Rig(tmp_path)
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


@contextmanager
def holder(folder, tmp_path, opener="cli"):
    """A real lock file in ``folder``'s `.lapse` held by a live child process; yields its pid.
    The child never outlives the block and sees a temp home, never the user's."""
    home = tmp_path / "child-home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    data = folder / ".lapse"
    data.mkdir(exist_ok=True)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], env=env)
    try:
        (data / lock.LOCK_FILE).write_text(
            json.dumps({"pid": child.pid, "opener": opener}), encoding="utf-8"
        )
        yield child.pid
    finally:
        child.kill()
        child.wait()


def listing(folder):
    """Every path under ``folder`` with its size and modification time."""
    found = {}
    for path in sorted(folder.rglob("*")):
        info = path.stat()
        found[str(path.relative_to(folder))] = (info.st_size, info.st_mtime_ns, path.is_dir())
    return found


def lock_bytes(folder):
    path = folder / ".lapse" / lock.LOCK_FILE
    return path.read_bytes(), path.stat().st_mtime_ns


def own_lock(folder):
    """Whether a lock file of this process exists."""
    try:
        data = json.loads((folder / ".lapse" / lock.LOCK_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return data.get("pid") == os.getpid()


def reasons(pid, opener="命令行"):
    return f"这个文件夹正被 {opener} 使用（进程 {pid}），现在只能浏览"


def prepared(rig, tmp_path, count=4):
    """A folder with step 1 done (cache, browse images, saved project with a range and keys)."""

    def edit(project):
        project.clip_range = (1, count - 1)
        project.keyframes = {"F001.ARW": {}}
        mark_done(project)

    return done_folder(rig, tmp_path, range(count), edit)


def attempt_everything(session):
    """Every edit, step, export and key the page could press; each must be refused."""
    results = [
        session.add_key(),
        session.remove_key(),
        session.adopt_suggested_range(),
        session.keep_all_frames(),
        session.set_level_enabled(False),
        session.set_level_strength(50),
        session.set_deflicker_threshold(0.05),
        session.set_deflicker_radius(5),
        session.set_deflicker_strength(50),
        session.set_export_size("4K"),
        session.set_export_fps(24),
        session.set_export_crf(20),
        session.set_export_engine("fallback"),
        session.set_export_deflicker(False),
        session.set_export_output("/tmp/never/out.mp4"),
        session.open_export(),
        session.start_export(),
        session.clean_export_frames(),
        session.cancel_step(1),
    ]
    results += [session.run_step(step) for step in range(1, 8)]
    return results


def play_and_move(session):
    session.set_frame(2)
    session.step(-1)
    session.set_source("visual")
    session.set_source("browse")
    session.set_fps(24)
    session.toggle_play()
    session.tick()
    session.toggle_play()


class Spies:
    """Records calls that must not happen while a folder is held."""

    def __init__(self, monkeypatch, rig):
        self.calls = []
        for module, name in (
            (lock, "acquire"),
            (step1, "meter_frames"),
            (ui_session, "compare_cache"),
            (ui_session, "reconcile_project"),
            (ui_session, "save"),
            (ui_session, "open_project"),
        ):
            real = getattr(module, name)

            def spy(*args, _name=name, _real=real, **kwargs):
                self.calls.append(_name)
                return _real(*args, **kwargs)

            monkeypatch.setattr(module, name, spy)
        self.rig = rig

    def only_the_load(self):
        """What the load itself may call: nothing that writes or meters."""
        return [c for c in self.calls if c == "meter_frames"]


def test_nothing_is_written_while_held(rig, tmp_path, monkeypatch):
    """UI-AC17: a held folder can be browsed, is not metered and refuses changes."""
    folder = make_folder(tmp_path, "a", 4)
    put(folder, 0, 1, 2, 3)
    with holder(folder, tmp_path) as pid:
        before, held = listing(folder), lock_bytes(folder)
        guarded = []
        real = guard.check_write

        def watch(target):
            guarded.append(str(target))
            return real(target)

        monkeypatch.setattr(guard, "check_write", watch)
        assert rig.session.load_folder(folder)
        rig.settle()
        assert rig.session.held == (pid, "命令行")
        assert listing(folder) == before
        play_and_move(rig.session)
        assert listing(folder) == before
        assert not any(attempt_everything(rig.session))
        assert listing(folder) == before and lock_bytes(folder) == held
        rig.session.dismiss()
        assert not any(attempt_everything(rig.session))
        rig.session.close()
        assert listing(folder) == before and lock_bytes(folder) == held
        assert not [p for p in guarded if str(folder.resolve()) in p or str(folder) in p]
        assert rig.decoder.calls == 0
        assert not (folder / ".lapse" / PROJECT_FILE).exists()
        assert not (folder / ".lapse" / "cache").exists()


def test_nothing_is_written_while_held_with_a_stored_project(rig, tmp_path):
    folder = prepared(rig, tmp_path)
    calls = rig.decoder.calls
    with holder(folder, tmp_path, "mcp") as pid:
        before, held = listing(folder), lock_bytes(folder)
        stored = (folder / ".lapse" / PROJECT_FILE).read_bytes()
        assert rig.session.load_folder(folder)
        rig.settle()
        assert listing(folder) == before
        play_and_move(rig.session)
        assert listing(folder) == before
        assert not any(attempt_everything(rig.session))
        assert listing(folder) == before
        rig.session.close()
        assert listing(folder) == before and lock_bytes(folder) == held
        assert (folder / ".lapse" / PROJECT_FILE).read_bytes() == stored
        assert lock.check(folder / ".lapse") == (pid, "mcp")
    assert rig.decoder.calls == calls


def test_the_holders_lock_is_untouched_and_none_is_taken(rig, tmp_path, monkeypatch):
    folder = prepared(rig, tmp_path)
    with holder(folder, tmp_path) as pid:
        held = lock_bytes(folder)
        spies = Spies(monkeypatch, rig)
        assert rig.session.load_folder(folder)
        rig.settle()
        session = rig.session
        after_load = list(spies.calls)
        assert not own_lock(folder) and session._locked is False
        for _ in range(3):
            assert not any(attempt_everything(session))
            assert not own_lock(folder) and session._locked is False
        assert spies.calls == after_load  # nothing since the load
        assert "save" not in spies.calls and "meter_frames" not in spies.calls
        assert lock_bytes(folder) == held
        assert lock.check(folder / ".lapse") == (pid, "cli")
        session.close()
        assert lock_bytes(folder) == held and not own_lock(folder)


def test_the_decoder_and_the_metering_are_never_used(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 4)
    with holder(folder, tmp_path):
        spies = Spies(monkeypatch, rig)
        assert rig.session.load_folder(folder)
        rig.settle()
        assert not any(attempt_everything(rig.session))
        assert rig.decoder.calls == 0
        for name in ("meter_frames", "compare_cache", "reconcile_project", "save", "open_project"):
            assert name not in spies.calls


@pytest.mark.parametrize("opener", ["ui", "cli", "mcp"])
def test_the_notice_names_the_holder(rig, tmp_path, opener):
    """UI-AC17: the notice names 界面, 命令行 or MCP 服务."""
    folder = make_folder(tmp_path, "a", 3)
    with holder(folder, tmp_path, opener) as pid:
        assert rig.session.load_folder(folder)
        rig.settle()
        state = rig.session.state(CONFIG)
        name = NAMES[opener]
        assert state["notice"] == {"title": "文件夹被占用", "text": reasons(pid, name)}
        project = state["project"]
        assert project["held"] == {"opener": name, "pid": pid}
        assert project["browse_only"] is False
        texts = [state["notice"]["text"], state["status_line"], json.dumps(project["held"])]
        for step in state["steps"]:
            texts += [step["tip"], step["display"]["text"], step["execute"]["tip"]]
        assert project["keys"]["reason"] == reasons(pid, name)
        for text in texts:
            assert not re.search(r"\b(ui|cli|mcp)\b", text), text


def test_an_unreadable_lock_is_shown_as_held(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)
    with holder(folder, tmp_path):
        held = lock_bytes(folder)
        before = listing(folder)
        ticks = iter(range(10**6))
        monkeypatch.setattr(lock, "_now", lambda: next(ticks) * 0.05)
        monkeypatch.setattr(lock, "_sleep", lambda seconds: None)

        def unreadable(path):
            raise PermissionError("busy")

        monkeypatch.setattr(lock, "_read_text", unreadable)
        assert rig.session.load_folder(folder)
        rig.settle()
        state = rig.session.state(CONFIG)
        text = "这个文件夹的锁文件读不出来，可能正被另一个程序使用，现在只能浏览"
        assert state["notice"] == {"title": "文件夹被占用", "text": text}
        assert state["status_line"] == "锁文件读不出来 · 只能浏览"
        assert not own_lock(folder) and rig.decoder.calls == 0
        assert lock_bytes(folder) == held and listing(folder) == before


def test_an_unknown_opener_reads_other_program(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    with holder(folder, tmp_path, "zz") as pid:
        assert rig.session.load_folder(folder)
        rig.settle()
        state = rig.session.state(CONFIG)
        assert state["notice"]["text"] == reasons(pid, "其他程序")
        assert state["project"]["held"] == {"opener": "其他程序", "pid": pid}
        assert "zz" not in json.dumps(state, ensure_ascii=False)
        assert "zz" not in repr(rig.session.held)


def test_a_held_folder_is_shown_as_usual(tmp_path):
    rig = Rig(tmp_path, quick=lambda path: None)
    try:
        folder = prepared(rig, tmp_path, 5)
        # frame 4 has no value in the cache: no browse image either
        (folder / ".lapse" / "cache" / "browse" / "F004.jpg").unlink()
        cache = folder / ".lapse" / "cache" / "frames.csv"
        lines = cache.read_text(encoding="utf-8").splitlines()
        cache.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
        before_state = None
        with holder(folder, tmp_path) as pid:
            assert rig.session.load_folder(folder)
            rig.settle()
            session = rig.session
            state = session.state(CONFIG)
            project = state["project"]
            table = project["table"]
            assert table["frames"] == [0, 1, 2, 3, 4]
            raw = table["cells"]["raw"]
            assert raw[4] is None and all(cell is not None for cell in raw[:4])
            assert project["clip_range"] == [1, 4]
            assert project["keyframe_frames"] == [1]
            scope = project["scope"]
            assert scope["color"][0] is not None and scope["color"][4] is None
            assert session.frame == 1 and project["focus"]["step"] == 1
            assert project["monitor"]["image"].startswith("file://")
            assert [s["name"] for s in project["sources"]][0] == "浏览图"
            assert project["monitor"]["note"] is None
            assert state["steps"][0]["state"] == "已完成"
            assert session.running is None and project["meter_label"] == ""
            before_state = project["readout"]["frame"]
            session.set_frame(3)
            assert session.state(CONFIG)["project"]["readout"]["frame"] != before_state
            session.step(-1)
            assert session.frame == 2
            session.toggle_play()
            assert session.state(CONFIG)["project"]["play"]["playing"] is True
            session.tick()
            assert session.frame == 3
            session.set_frame(4)  # no browse image: the quick preview, none from this stub
            assert session.state(CONFIG)["project"]["monitor"]["image"] is None
            assert session.held == (pid, "命令行")
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


def test_the_quick_preview_shows_when_no_browse_image_exists(tmp_path):
    import numpy as np

    shown = np.full((8, 8, 3), 90, np.uint8)
    rig = Rig(tmp_path, quick=lambda path: shown)
    try:
        folder = make_folder(tmp_path, "a", 3)
        with holder(folder, tmp_path):
            assert rig.session.load_folder(folder)
            rig.settle()
            image = rig.session.state(CONFIG)["project"]["monitor"]["image"]
            assert image.startswith("data:image/jpeg")
            assert not (folder / ".lapse" / "cache").exists()
            assert (folder / ".lapse").is_dir() and len(listing(folder)) == 5
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


def test_steps_keys_and_tips_while_held(rig, tmp_path):
    folder = prepared(rig, tmp_path)
    token = rig.session._focus_token
    with holder(folder, tmp_path) as pid:
        assert rig.session.load_folder(folder)
        rig.settle()
        assert rig.session._focus_token == token + 1  # once per held load
        state = rig.session.state(CONFIG)
        reason = reasons(pid)
        steps = state["steps"]
        assert steps[0]["state"] == "已完成"
        for step in steps[1:]:
            assert step["state"] == "还不能做" and step["tip_alert"] is True
            lines = step["tip"].split("\n")
            assert len(lines) == 2 and lines[1] == reason
            assert step["execute"]["enabled"] is False and reason in step["execute"]["tip"]
        assert not any(s["execute"]["enabled"] for s in steps if s["step"] > 1)
        choice = steps[0]["display"].get("choice")
        if choice is not None:
            assert choice["enabled"] is False and reason in choice["tip"]
        assert steps[0]["execute"]["enabled"] is False
        assert steps[0]["execute"]["tip"].endswith(reason)
        project = state["project"]
        assert project["keys"] == {"add": False, "remove": False, "reason": reason}
        focus = project["focus"]
        assert focus["step"] == 1 and focus["refine"] is False and focus["token"] > 0
        assert focus["token"] == token + 1
        assert state["status_line"] == "被 命令行 使用 · 只能浏览"
        assert state["tips"] is not None


def test_a_held_folder_without_step_one_done(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    with holder(folder, tmp_path) as pid:
        assert rig.session.load_folder(folder)
        rig.settle()
        state = rig.session.state(CONFIG)
        assert state["steps"][0]["state"] != "已完成"
        assert not any(s["execute"]["enabled"] for s in state["steps"])
        first = state["steps"][0]["execute"]
        assert first["tip"].endswith(reasons(pid)) and first["style"] != "orange"
        assert rig.session.project.workflow.status(1) is not Status.DONE


def test_the_status_line_stays_after_the_notice_is_closed(rig, tmp_path):
    folder = prepared(rig, tmp_path)
    with holder(folder, tmp_path) as pid:
        assert rig.session.load_folder(folder)
        rig.settle()
        before = listing(folder)
        rig.session.dismiss()
        state = rig.session.state(CONFIG)
        assert state["notice"] is None
        assert state["project"]["held"] == {"opener": "命令行", "pid": pid}
        assert "命令行" in state["status_line"] and "只能浏览" in state["status_line"]
        assert not any(attempt_everything(rig.session))
        assert rig.session.held == (pid, "命令行")
        assert listing(folder) == before


def test_a_holder_that_exits_does_not_make_the_folder_writable(rig, tmp_path, monkeypatch):
    folder = prepared(rig, tmp_path)
    with holder(folder, tmp_path) as pid:
        assert rig.session.load_folder(folder)
        rig.settle()
    # the child is gone now; the session still shows the folder
    assert lock.check(folder / ".lapse") is None
    before = listing(folder)
    spies = Spies(monkeypatch, rig)
    for _ in range(3):
        assert not any(attempt_everything(rig.session))
        rig.session.tick()
        rig.dispatcher.drain()
    assert rig.session.held == (pid, "命令行") and rig.session._locked is False
    assert spies.calls == [] and listing(folder) == before and not own_lock(folder)


def test_clicking_the_folder_again_checks_the_holder(rig, tmp_path):
    folder = prepared(rig, tmp_path)
    with holder(folder, tmp_path) as pid:
        assert rig.session.load_folder(folder)
        rig.settle()
        before = listing(folder)
        assert rig.session.load_folder(folder)  # still held: the held state again
        rig.settle()
        assert rig.session.held == (pid, "命令行") and listing(folder) == before
        assert rig.session.notice["title"] == "文件夹被占用"
    assert rig.session.load_folder(folder)  # the holder is gone: a stale lock, loaded as usual
    rig.settle()
    session = rig.session
    assert session.held is None and session.notice is None
    assert session.state(CONFIG)["project"]["held"] is None
    assert read_project(folder / ".lapse").workflow.status(1) is Status.DONE
    assert session.state(CONFIG)["project"]["keys"]["remove"] is True  # writable again
    assert session.remove_key() is True


def test_the_recheck_meters_a_folder_that_was_never_metered(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 4)
    with holder(folder, tmp_path):
        assert rig.session.load_folder(folder)
        rig.settle()
        assert rig.decoder.calls == 0
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == 4
    assert (folder / ".lapse" / PROJECT_FILE).is_file()
    assert rig.session.held is None and rig.session.notice is None
    assert rig.session.state(CONFIG)["notice"] is None


def test_closing_and_changing_folder_leave_nothing_behind(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    other = make_folder(tmp_path, "b", 2)
    with holder(folder, tmp_path):
        assert rig.session.load_folder(folder)
        rig.settle()
        held = lock_bytes(folder)
        assert rig.session.load_folder(other)
        rig.settle()
        session = rig.session
        assert session.held is None and session.notice is None
        state = session.state(CONFIG)
        assert state["project"]["held"] is None and state["notice"] is None
        assert rig.decoder.calls == 2  # `other` metered normally
        assert session.load_folder(folder)
        rig.settle()
        assert session.held is not None
        session.close()
        assert session.held is None and session.notice is None
        assert lock_bytes(folder) == held  # a lock this process did not take is left alone


def test_a_changed_held_folder_gets_no_change_notice(rig, tmp_path, monkeypatch):
    folder = prepared(rig, tmp_path)
    put(folder, 4)
    stored = (folder / ".lapse" / PROJECT_FILE).read_bytes()
    stamps = cache_stamps(folder / ".lapse")
    seen = []
    for name in ("compare_cache", "reconcile_project"):
        monkeypatch.setattr(ui_session, name, lambda *a, _n=name, **k: seen.append(_n))
    with holder(folder, tmp_path):
        before = listing(folder)
        assert rig.session.load_folder(folder)
        rig.settle()
        assert rig.session.notice["title"] == "文件夹被占用"
        assert listing(folder) == before and seen == []
        assert (folder / ".lapse" / PROJECT_FILE).read_bytes() == stored
        assert cache_stamps(folder / ".lapse") == stamps
        assert len(rig.session.state(CONFIG)["project"]["table"]["frames"]) == 5


# --- reads that fail while the holder writes ---


class Once:
    """Raises ``error`` on the first call, then calls the real function."""

    def __init__(self, real, error):
        self.real, self.error, self.count = real, error, 0

    def __call__(self, *args, **kwargs):
        self.count += 1
        if self.count == 1:
            raise self.error
        return self.real(*args, **kwargs)


@pytest.mark.parametrize("error", [PermissionError("busy"), OSError("busy")])
@pytest.mark.parametrize(
    "name", ["_csv_rows", "cached_lums", "read_metas", "_file_image", "_deflicked", "colors_job"]
)
def test_a_read_that_fails_once_shows_nothing_for_that_item(tmp_path, monkeypatch, name, error):
    rig = Rig(tmp_path, quick=lambda path: None)
    try:
        folder = prepared(rig, tmp_path)
        rig.session.colors_fn = ui_session.colors_job
        flaky = Once(getattr(ui_session, name), error)
        with holder(folder, tmp_path):
            before = listing(folder)
            monkeypatch.setattr(ui_session, name, flaky)
            if name == "colors_job":
                rig.session.colors_fn = flaky
            assert rig.session.load_folder(folder)
            rig.settle()
            state = rig.session.state(CONFIG)  # no exception
            assert rig.session.running is None and state["project"]["held"] is not None
            rig.session.suggested_range()
            rig.session.set_source("deflick")
            rig.session.state(CONFIG)
            rig.session.set_source("browse")
            assert listing(folder) == before and rig.decoder.calls == 4
            # the stub works now: a later build shows the item
            rig.session._reload_table()
            rig.session._shown = None
            later = rig.session.state(CONFIG)["project"]
            assert len(later["table"]["frames"]) == 4
            assert later["monitor"]["image"] is not None
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


@pytest.mark.parametrize("target", ["cache/frames.csv", "frames.csv"])
def test_a_half_written_table_file_shows_no_rows_from_it(tmp_path, target):
    rig = Rig(tmp_path, quick=lambda path: None)
    try:
        folder = prepared(rig, tmp_path)
        path = folder / ".lapse" / target
        if not path.exists():
            path.write_text("position,file,lum,corr\n", encoding="utf-8")
        text = path.read_text(encoding="utf-8")
        path.write_text(text[: len(text) // 2 + 3], encoding="utf-8")  # cut mid-row
        with holder(folder, tmp_path):
            before = listing(folder)
            assert rig.session.load_folder(folder)
            rig.settle()
            state = rig.session.state(CONFIG)
            assert state["project"]["held"] is not None and rig.session.running is None
            assert len(state["project"]["table"]["frames"]) == 4  # the rows of the info
            assert listing(folder) == before
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


def test_a_half_written_cache_shows_no_cached_values(tmp_path):
    rig = Rig(tmp_path, quick=lambda path: None)
    try:
        folder = prepared(rig, tmp_path)
        path = folder / ".lapse" / "cache" / "frames.csv"
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join(lines[:2]) + "\n" + lines[2][:20], encoding="utf-8")
        with holder(folder, tmp_path):
            assert rig.session.load_folder(folder)
            rig.settle()
            state = rig.session.state(CONFIG)
            assert state["project"]["held"] is not None and rig.session.running is None
            raw = state["project"]["table"]["cells"]["raw"]
            assert len(raw) == 4 and all(cell is None for cell in raw)  # no cached value shown
            assert rig.decoder.calls == 4
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


def test_a_failing_quick_preview_shows_no_image(tmp_path):
    def broken(path):
        raise PermissionError("busy")

    rig = Rig(tmp_path, quick=broken)
    try:
        folder = make_folder(tmp_path, "a", 3)
        with holder(folder, tmp_path):
            assert rig.session.load_folder(folder)
            rig.settle()
            assert rig.session.state(CONFIG)["project"]["monitor"]["image"] is None
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


# --- the other notices (UI-AC21) and the old text ---


def test_every_notice_has_one_shape(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)
    with holder(folder, tmp_path):
        assert rig.session.load_folder(folder)
        rig.settle()
        held = rig.session.state(CONFIG)["notice"]
    failed = ui_session.failure_notice(RuntimeError("x"), 4, None)
    assert BROWSE_ONLY_NOTICE["text"] == "这个文件夹不能写入，只能浏览。把照片拷到硬盘上再处理"
    from lapse.ui_state import build_state

    states = [
        build_state(None, CONFIG, (), notice=notice)["notice"]
        for notice in (held, failed, BROWSE_ONLY_NOTICE)
    ]
    for notice in states:
        assert set(notice) == {"title", "text"} and notice["title"] and notice["text"]
        assert len(notice["title"]) <= 8


def test_the_old_text_stays_for_the_lock_taken_on_an_edit(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    assert rig.session.load_folder(folder)
    rig.settle()
    data = folder / ".lapse"
    rig.session.close()
    with holder(folder, tmp_path, "cli"):
        assert rig.session.open_dir(data)
        assert rig.session.held is None
        assert rig.session.set_level_enabled(False) is False
        text = rig.session.notice["text"]
        assert "没有写入" == rig.session.notice["title"] and "请先关掉它再改" in text
        held = None
        assert held is None


def test_the_held_state_never_has_the_old_text(rig, tmp_path):
    folder = prepared(rig, tmp_path)
    with holder(folder, tmp_path):
        assert rig.session.load_folder(folder)
        rig.settle()
        attempt_everything(rig.session)
        text = json.dumps(rig.session.state(CONFIG), ensure_ascii=False)
        assert "没有写入" not in text and "请先关掉它再改" not in text


def test_a_holder_gone_between_the_click_and_the_task_leaves_a_done_folder_alone(
    rig, tmp_path, monkeypatch
):
    """The click saw a holder, the task must not take over: no lock, no `complete(1)`, no save."""

    def edit(project):
        project.workflow.complete(7, engine="fallback")

    folder = done_folder(rig, tmp_path, range(4), edit)
    data = folder / ".lapse"
    stored = (data / PROJECT_FILE).read_bytes()
    before_project = read_project(data)
    real = lock.check
    calls = []

    def first_call_held(project_dir):
        calls.append(1)
        return (4242, "cli") if len(calls) == 1 else real(project_dir)

    monkeypatch.setattr(lock, "check", first_call_held)
    spies = Spies(monkeypatch, rig)
    before = listing(folder)
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert session.held == (4242, "命令行") and "acquire" not in spies.calls
    assert listing(folder) == before and not own_lock(folder)
    assert (data / PROJECT_FILE).read_bytes() == stored
    after = read_project(data)
    assert after.workflow.runs == before_project.workflow.runs
    assert after.workflow.is_stale(7) == before_project.workflow.is_stale(7)
    assert after.workflow.exported == before_project.workflow.exported
    assert session.frame == (after.clip_range or (0, 0))[0]
    assert rig.decoder.calls == 4  # only the first load metered


def test_read_table_skips_a_malformed_row_for_every_folder(rig, tmp_path):
    from lapse.ui_session import read_table

    folder = done_folder(rig, tmp_path, range(4))
    path = folder / ".lapse" / "cache" / "frames.csv"
    path.write_text(path.read_text(encoding="utf-8") + "9\n", encoding="utf-8")
    table = read_table(folder / ".lapse", read_project(folder / ".lapse"))
    assert table is not None and len(table.files) == 4


def test_a_quick_preview_that_keeps_failing_is_not_read_on_every_state(tmp_path):
    reads = []

    def broken(path):
        reads.append(path)
        raise ValueError("corrupt")

    rig = Rig(tmp_path, quick=broken)
    try:
        folder = make_folder(tmp_path, "a", 3)
        with holder(folder, tmp_path):
            assert rig.session.load_folder(folder)
            rig.settle()
            for _ in range(5):
                assert rig.session.state(CONFIG)["project"]["monitor"]["image"] is None
                rig.session.tick()
            assert len(reads) == 1
            assert rig.session.load_folder(folder)  # clicked again: read again
            rig.settle()
            rig.session.state(CONFIG)
            assert len(reads) == 2
    finally:
        rig.session.close()
        rig.scheduler.shutdown()
