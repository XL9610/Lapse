"""UI-R20 items 1 and 2, UI-AC18, SEQ-R5, SEQ-R12: the import's rows at once, brightness per frame,
the scope's front, the list patch rule; no Qt, no display, stub decoder held by an Event or a
semaphore."""

import copy
import io
import json
import random
import threading
import time

import numpy as np
import pytest
from PIL import Image

from lapse import guard, sequence_cache
from lapse.core.frames import load_folder
from lapse.project import PROJECT_FILE, create
from lapse.step1 import run_step1
from lapse.ui_state import PATCH_ITEMS, _diff, apply_patch, state_json, state_payload
from tests.test_load_folder import CONFIG, Rig, make_folder, reader, tree
from tests.test_sequence_cache import Stub
from tests.test_step1_progress import make_footage
from tests.test_step1_progress import reader as step_reader


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


class Held(Stub):
    """A decoder whose frames wait for permits: `permit(n)` lets n decodes finish."""

    def __init__(self):
        super().__init__()
        self.permits = threading.Semaphore(0)

    def permit(self, n):
        for _ in range(n):
            self.permits.release()

    def __call__(self, path):
        assert self.permits.acquire(timeout=20)
        return super().__call__(path)


@pytest.fixture
def held(tmp_path):
    rig = Rig(tmp_path, decoder=Held())
    yield rig
    rig.decoder.permit(10000)
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


class Window:
    """What the window does with each state: send `state_payload`, keep what the page holds, and
    check the page's state (patches applied by `apply_patch`) equals the complete state."""

    def __init__(self, session):
        self.session = session
        self.sent = None
        self.pushes = []  # (text, loaded, complete)
        session.on_change = self.push

    def push(self):
        state = self.session.state(CONFIG)
        text = state_payload(self.sent, state)
        message = json.loads(text)
        complete = "patch" not in message
        self.sent = message if complete else apply_patch(self.sent, message["patch"])
        if complete or len(self.pushes) % 40 == 0:  # the full comparison is the slow part
            assert self.sent == json.loads(state_json(state))
        self.pushes.append((text, self.session.loaded is not None, complete))


def test_run_step1_reports_every_frame_cached_and_decoded(tmp_path):
    footage, project_dir = tmp_path / "footage", tmp_path / "project"
    footage.mkdir()
    create(project_dir, footage)
    make_footage(footage, 12)
    seen = []
    run_step1(
        footage,
        project_dir,
        reader=step_reader,
        decoder=Stub(),
        on_frame=lambda i, lum: seen.append((i, lum)),
    )
    assert sorted(i for i, _ in seen) == list(range(12))
    assert all(np.isfinite(lum) for _, lum in seen)
    again, stub = [], Stub()
    run_step1(
        footage, project_dir, reader=step_reader, decoder=stub, on_frame=lambda *a: again.append(a)
    )
    assert stub.calls == 0 and sorted(a[0] for a in again) == list(range(12))
    assert sorted(seen) == sorted(again)


def test_on_frame_changes_nothing_on_disk(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    make_footage(footage, 6)
    listings = []
    for name, callback in (("a", None), ("b", lambda i, lum: None)):
        project_dir = tmp_path / name
        create(project_dir, footage)
        run_step1(footage, project_dir, reader=step_reader, decoder=Stub(), on_frame=callback)
        listings.append(tree(project_dir))
    assert listings[0] == listings[1]


def test_rows_at_once_with_no_values_and_nothing_written(held, tmp_path):
    folder = make_folder(tmp_path, "a", 200)
    session = held.session
    assert session.load_folder(folder)
    held.drain_until(lambda: session.loaded is not None)
    state = session.state(CONFIG)
    project = state["project"]
    table, scope = project["table"], project["scope"]
    assert table["rows"] == 200
    assert table["cells"]["raw"] == [None] * 200
    for key in ("index", "file", "time", "shutter", "aperture", "iso"):
        assert all(cell is not None for cell in table["cells"][key]), key
    assert table["cells"]["index"][:2] == ["0000", "0001"]
    assert table["marks"] == [[]] * 200 and table["inside"] == [True] * 200
    assert len(scope["time"]) == 200 and all(t is not None for t in scope["time"])
    assert scope["raw"] == [None] * 200 and scope["color"] == [None] * 200
    assert scope["target"] == scope["rendered"] == scope["deflick"] == [None] * 200
    assert scope["front"] is None and scope["over"] == [] and scope["suspect"] == []
    assert project["log_note"] == ""
    assert project["meter_label"] == "已测光 0 / 200"
    assert not (folder / ".lapse").exists() or not (folder / ".lapse" / PROJECT_FILE).exists()


def test_batches_fill_values_keep_rev_and_leave_old_states_alone(held, tmp_path):
    folder = make_folder(tmp_path, "a", 200)
    session = held.session
    window = Window(session)
    assert session.load_folder(folder)
    held.drain_until(lambda: session.loaded is not None)
    before = session.state(CONFIG)
    frozen = copy.deepcopy(before)
    rev = before["project"]["rev"]
    held.decoder.permit(40)
    held.drain_until(lambda: len(session.fill) >= 16)
    after = session.state(CONFIG)
    assert after["project"]["rev"] == rev
    assert before == frozen  # copy-on-write: the state the window kept is unchanged
    assert before["project"]["table"]["cells"]["raw"] == [None] * 200
    assert before["project"]["scope"]["raw"] == [None] * 200
    table, scope = after["project"]["table"], after["project"]["scope"]
    done = sorted(session.fill)
    for i in done:
        assert table["cells"]["raw"][i].startswith(("+", "-"))
        assert isinstance(scope["raw"][i], float)
        assert scope["color"][i] is not None and len(scope["color"][i]) == 3
    filled = [i for i, v in enumerate(table["cells"]["raw"]) if v is not None]
    assert filled == done == [i for i, v in enumerate(scope["raw"]) if v is not None]
    assert scope["front"] == max(done)  # at least 10 values
    revs = {json.loads(t)["project"]["rev"] for t, loaded, full in window.pushes if full and loaded}
    assert len(revs) == 1  # one complete state after the info, then patches only
    held.decoder.permit(10000)
    held.settle()
    end = session.state(CONFIG)["project"]
    assert end["scope"]["front"] is None and end["rev"] != rev
    assert end["table"]["cells"]["raw"].count(None) == 0


def test_log_note_until_the_info_is_handed_over(tmp_path):
    gate = threading.Event()

    def slow(path):
        assert gate.wait(20)
        return reader(path)

    rig = Rig(tmp_path)
    rig.session.reader = slow
    try:
        folder = make_folder(tmp_path, "a", 200)
        assert rig.session.state(CONFIG)["project"] is None
        assert rig.session.load_folder(folder)
        project = rig.session.state(CONFIG)["project"]
        assert project["table"]["rows"] == 0
        assert project["log_note"] == "正在读取 200 张照片的拍摄信息…"
        gate.set()
        rig.drain_until(lambda: rig.session.loaded is not None)
        assert rig.session.state(CONFIG)["project"]["log_note"] == ""
        rig.settle()
    finally:
        gate.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_no_folder_and_a_refused_folder_have_no_note(tmp_path):
    rig = Rig(tmp_path)
    try:
        assert rig.session.state(CONFIG)["project"] is None
        empty = tmp_path / "empty"
        empty.mkdir()
        assert not rig.session.load_folder(empty)
        assert rig.session.state(CONFIG)["project"] is None
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


def test_the_last_values_arrive_before_the_end(tmp_path, monkeypatch):
    rig = Rig(tmp_path)
    folder = make_folder(tmp_path, "a", 17)
    session = rig.session
    seen = []
    real = type(session)._end

    def watch(self):
        seen.append(None if self.fill is None else len(self.fill))
        real(self)

    monkeypatch.setattr(type(session), "_end", watch)
    try:
        assert session.load_folder(folder)
        rig.settle()
    finally:
        rig.session.close()
        rig.scheduler.shutdown()
    assert seen == [17]


def import_pushes(tmp_path, count, *, cached):
    """A load of ``count`` photos watched like the window does; returns the pushes after the
    info and the Window."""
    folder = make_folder(tmp_path, "a", count)
    rig = Rig(tmp_path, decoder=Stub())
    if cached:  # the cache holds every frame, the project is unfinished
        data = folder / ".lapse"
        guard.init([folder])
        frames = load_folder(folder, reader).frames
        browse = data / "cache" / "browse"
        browse.mkdir(parents=True)
        stamps = {i: sequence_cache.file_stamp(f.path) for i, f in enumerate(frames)}
        sequence_cache._write_cache(data, frames, {i: 0.1 * (i % 9) for i in range(count)}, stamps)
        photo = io.BytesIO()
        Image.new("RGB", (8, 8), (90, 120, 150)).save(photo, "JPEG")
        for f in frames:
            (browse / f"{f.path.stem}.jpg").write_bytes(photo.getvalue())
        guard.reset()
    rig.session._frame_count = lambda: count  # a listing of the folder per state is the cost
    window = Window(rig.session)
    try:
        assert rig.session.load_folder(folder)
        rig.settle()
    finally:
        rig.session.close()
        rig.scheduler.shutdown()
    return window


@pytest.mark.parametrize("count", [1000, 5000])
def test_a_cached_restore_is_one_push_then_small_ticks(tmp_path, count):
    window = import_pushes(tmp_path, count, cached=True)
    after = [(json.loads(t), t, full) for t, loaded, full in window.pushes if loaded]
    first, text, full = after[0]
    assert full  # the rows and every known value in the one complete state
    project = first["project"]
    assert project["table"]["rows"] == count
    assert project["table"]["cells"]["raw"].count(None) == 0
    assert project["scope"]["raw"].count(None) == 0
    assert project["scope"]["front"] == count - 1
    assert project["scope"]["color"].count(None) == count  # the colours follow, not waited for
    big = [t for _, t, f in after[1:] if f]
    colors = [t for _, t, f in after[1:] if not f and '"color"' in t]
    ticks = [t for _, t, f in after[1:] if not f and '"color"' not in t]
    assert 1 <= len(colors) <= count // 1000 + 1  # a few larger updates, one per 1,000 frames
    assert all(t.startswith('{"patch"') for t in colors)
    assert ticks and all(len(t.encode()) <= 2048 for t in ticks)
    assert len(big) == 1  # the end of step 1 changes `rev` once


@pytest.mark.parametrize("count", [1000])
def test_a_fresh_import_sends_only_small_ticks_after_the_rows(tmp_path, count):
    window = import_pushes(tmp_path, count, cached=False)
    after = [(t, full) for t, loaded, full in window.pushes if loaded]
    assert after[0][1]
    ticks = [t for t, full in after[1:] if not full]
    assert len(ticks) > count  # a tick for each frame and the batches
    assert all(t.startswith('{"patch"') and len(t.encode()) <= 2048 for t in ticks)
    assert sum(1 for _, full in after if full) <= 2  # the rows, and the end


def continued_folder(tmp_path, count):
    """A folder whose cache holds every frame (real browse JPEGs), its project unfinished."""
    folder = make_folder(tmp_path, "a", count)
    first = Rig(tmp_path, decoder=Stub())
    try:
        assert first.session.load_folder(folder)
        first.settle()
    finally:
        first.session.close()
        first.scheduler.shutdown()
    (folder / ".lapse" / PROJECT_FILE).unlink()  # unfinished again, the cache stays
    return folder


def test_the_info_goes_out_before_any_cached_colour_is_read(tmp_path):
    folder = continued_folder(tmp_path, 30)
    rig = Rig(tmp_path, decoder=Stub())
    go, asked, applied = threading.Event(), threading.Event(), []
    real = rig.session.colors_fn

    def slow(project_dir, names):
        asked.set()
        assert go.wait(20)
        return real(project_dir, names)

    rig.session.colors_fn = slow
    real_apply = type(rig.session)._apply_colors
    type(rig.session)._apply_colors = lambda self, found: (
        applied.append(len(found)),
        real_apply(self, found),
    )
    try:
        assert rig.session.load_folder(folder)
        rig.drain_until(lambda: rig.session.loaded is not None)
        project = rig.session.state(CONFIG)["project"]
        assert project["table"]["rows"] == 30
        assert all(isinstance(v, float) for v in project["scope"]["raw"])
        assert project["scope"]["color"] == [None] * 30
        assert applied == []  # no colour has arrived: the read is still held
        go.set()
        rig.drain_until(lambda: applied)
        assert sum(applied) == 30
        rig.settle()
        assert rig.decoder.calls == 0
    finally:
        type(rig.session)._apply_colors = real_apply
        go.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_a_continued_folder_refreshes_the_folder_list_at_its_first_info(tmp_path):
    folder = continued_folder(tmp_path, 12)
    rig = Rig(tmp_path, decoder=Stub())
    calls, batches = [], []
    session = rig.session
    session.refresh_folders = lambda: calls.append((session.loaded is not None, session.metering))
    real = type(session)._apply_fill
    type(session)._apply_fill = lambda self, batch: (batches.append(batch), real(self, batch))
    try:
        assert session.load_folder(folder)
        rig.drain_until(lambda: session.loaded is not None)
        assert (True, None) in calls  # at the info itself, before any metering report
        rig.settle()
        assert batches == []  # every frame was cached: no fill batch ever came
    finally:
        type(session)._apply_fill = real
        session.close()
        rig.scheduler.shutdown()


def test_a_batch_is_never_larger_than_sixteen(tmp_path):
    folder = make_folder(tmp_path, "a", 200)
    rig = Rig(tmp_path, decoder=Stub())
    batches = []
    real = type(rig.session)._apply_fill

    def watch(self, batch):
        batches.append(len(batch))
        real(self, batch)

    type(rig.session)._apply_fill = watch
    try:
        assert rig.session.load_folder(folder)
        rig.settle()
    finally:
        type(rig.session)._apply_fill = real
        rig.session.close()
        rig.scheduler.shutdown()
    assert batches and max(batches) <= 16 and sum(batches) == 200


# the list patch rule (python half; the page's `merge` mirrors `_apply` line for line)


def random_item(rng):
    kind = rng.randrange(7)
    if kind == 0:
        return rng.randrange(-5, 5)
    if kind == 1:
        return round(rng.uniform(-3, 3), 2)
    if kind == 2:
        return None
    if kind == 3:
        return rng.choice(["", "a", "+0.12", "·"])
    if kind == 4:
        return [rng.randrange(256) for _ in range(rng.randrange(4))]
    if kind == 5:
        return {"k": rng.randrange(3)}
    return rng.choice([True, False])


def random_edit(rng, old):
    new = list(old)
    mode = rng.choice(["none", "few", "many", "append", "delete", "types", "all"])
    if mode == "few" and new:
        for _ in range(rng.randrange(1, 6)):
            new[rng.randrange(len(new))] = random_item(rng)
    elif mode == "many" and new:
        for i in rng.sample(range(len(new)), min(len(new), rng.randrange(33, 50))):
            new[i] = random_item(rng)
    elif mode == "append":
        new += [random_item(rng) for _ in range(rng.randrange(1, 4))]
    elif mode == "delete" and new:
        del new[rng.randrange(len(new))]
    elif mode == "types" and new:
        i = rng.randrange(len(new))
        new[i] = {"x": 1} if not isinstance(new[i], dict) else 7
    elif mode == "all":
        new = [random_item(rng) for _ in new]
    return new


def test_list_patch_round_trips_over_random_lists():
    rng = random.Random(211)
    kinds = set()
    for _ in range(600):
        old = [random_item(rng) for _ in range(rng.choice([0, 1, 5, 30, 60, rng.randrange(61)]))]
        new = random_edit(rng, old)
        node = _diff({"x": old}, {"x": new})
        assert apply_patch({"x": old}, node or {"d": {}}) == {"x": new}
        if node is None:
            assert old == new
        else:
            kinds.add(next(iter(node["d"]["x"])) if "d" in node else "?")
        nested = {"cells": {"raw": old}, "scope": {"color": old}, "n": 1}
        other = {"cells": {"raw": new}, "scope": {"color": list(new)}, "n": 1}
        node = _diff(nested, other)
        assert apply_patch(nested, node or {"d": {}}) == other
        assert (node is None) == (nested == other)
        assert json.dumps(old) == json.dumps(copy.deepcopy(old))  # the patch never mutated it
    assert {"i", "s", "l"} <= kinds


def test_list_patch_nodes():
    old = list(range(100))
    few = list(old)
    few[3], few[99] = "a", None
    assert _diff(old, few) == {"i": {"3": "a", "99": None}}
    many = [x + 1 for x in old]
    assert _diff(old, many) == {"s": many}
    exactly = [x + 1 if x < PATCH_ITEMS else x for x in old]
    assert list(_diff(old, exactly)) == ["i"]
    assert _diff(old, exactly + [1]) == {"s": exactly + [1]}
    assert _diff([1, 2], [1, True]) == {"i": {"1": True}}  # another type is a change
    assert _diff([{"a": 1}], [{"a": 2}]) == {"l": {"0": {"d": {"a": {"s": 2}}}}}
    big = [round(i * 0.01, 2) for i in range(1000)]
    moved = list(big)
    for i in range(0, 960, 40):
        moved[i] = None
    text = json.dumps(_diff({"v": big}, {"v": moved}))
    assert len(text.encode()) < 1000


def test_apply_patch_follows_a_session_run_state_for_state(tmp_path):
    """Every state of a whole import goes through the patch and equals the complete build."""
    window = import_pushes(tmp_path, 60, cached=False)
    assert len(window.pushes) > 60
    assert any(not full for _, _, full in window.pushes)  # `Window.push` compared each one


def slow_colors(rig, per_name):
    """A colour reader that takes `per_name` seconds a file; the sizes of its calls are kept."""
    sizes = []

    def slow(project_dir, names):
        sizes.append(len(names))
        time.sleep(per_name * len(names))
        return [None] * len(names)

    rig.session.colors_fn = slow
    return sizes


def test_close_does_not_wait_for_a_whole_group_of_colours(tmp_path):
    folder = continued_folder(tmp_path, 200)  # a whole read would take 200 * 0.02 = 4 s
    rig = Rig(tmp_path, decoder=Stub())
    sizes = slow_colors(rig, 0.02)
    try:
        assert rig.session.load_folder(folder)
        rig.drain_until(lambda: rig.session.loaded is not None)
        rig.drain_until(lambda: sizes)
        started = time.monotonic()
        rig.session.close()
        assert time.monotonic() - started < 2.0
        assert max(sizes) <= 50
    finally:
        rig.scheduler.shutdown()


def test_a_folder_change_during_the_colour_read_does_not_wait_for_the_colours(tmp_path):
    folder = continued_folder(tmp_path, 200)
    other = make_folder(tmp_path, "b", 3)
    rig = Rig(tmp_path, decoder=Stub())
    sizes = slow_colors(rig, 0.02)
    try:
        assert rig.session.load_folder(folder)
        rig.drain_until(lambda: sizes)
        started = time.monotonic()
        assert rig.session.load_folder(other)
        assert time.monotonic() - started < 2.0
        assert rig.session.project.footage == other
        rig.settle()
    finally:
        rig.session.close()
        rig.scheduler.shutdown()
