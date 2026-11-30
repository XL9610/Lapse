"""#222: the photo and preview counts are remembered; a state build lists no folder. They are listed
again at a load, the end of a task, `refresh_folders` and `close`. Tmp folders only."""

import pytest

from lapse import ui_session
from tests import test_load_folder as base
from tests.test_held_folder import holder, listing, prepared
from tests.test_import_done import quick
from tests.test_import_fill import Held
from tests.test_load_folder import CONFIG, Rig, make_folder
from tests.test_range_choice import COUNT, gapped_reader


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "reader", gapped_reader)
    rig = Rig(tmp_path, quick=quick)
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def loaded(rig, tmp_path):
    folder = make_folder(tmp_path, "a", COUNT)
    assert rig.session.load_folder(folder)
    rig.settle()
    return folder, rig.session


def no_choice(session):
    assert session.suggested_range() is None
    before = session.project.clip_range, session.project.range_chosen
    assert session.adopt_suggested_range() is False
    assert session.keep_all_frames() is False
    assert (session.project.clip_range, session.project.range_chosen) == before


class Counter:
    def __init__(self, monkeypatch, name):
        self.calls = []
        real = getattr(ui_session, name)

        def wrapped(folder):
            self.calls.append(folder)
            return real(folder)

        monkeypatch.setattr(ui_session, name, wrapped)

    def count(self, part):
        return sum(1 for f in self.calls if f.name == part)


def listings(session, counters, builds):
    for _ in range(builds):
        session.state(CONFIG)
    return tuple(len(c.calls) for c in counters)


def test_a_state_build_lists_no_folder_during_an_import(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "reader", gapped_reader)
    rig = Rig(tmp_path, decoder=Held(), quick=quick)
    try:
        folder = make_folder(tmp_path, "a", COUNT)
        session = rig.session
        assert session.load_folder(folder)
        rig.drain_until(lambda: session.loaded is not None)
        rig.decoder.permit(3)
        rig.drain_until(lambda: session.metering is not None and session.metering[0] >= 1)
        counters = Counter(monkeypatch, "list_arw"), Counter(monkeypatch, "_previews")
        few = listings(session, counters, 10)
        many = listings(session, counters, 990)  # 1,000 builds in all
        assert many == few and sum(many) <= 2
    finally:
        rig.decoder.permit(10000)
        rig.release.set()
        rig.session.close()
        rig.scheduler.shutdown()


@pytest.mark.parametrize("change", ["remove", "add"])
def test_a_changed_folder_gives_no_range_choice_after_a_refresh_or_a_load(rig, tmp_path, change):
    folder, session = loaded(rig, tmp_path)
    assert session.suggested_range() is not None
    if change == "remove":
        (folder / "F002.ARW").unlink()
    else:
        (folder / "F100.ARW").write_bytes(b"")
    session.refresh_folders()
    no_choice(session)
    session.close()
    assert session.load_folder(folder)
    rig.settle()
    # the load measured the folder as it is now: any suggestion fits the new count
    count = session._frame_count()
    assert count == COUNT + (1 if change == "add" else -1)
    suggested = session.suggested_range()
    assert suggested is None or suggested[1] < count


def test_a_task_end_lists_the_previews_and_photos_again(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.state(CONFIG)["project"]["frame_count"] == COUNT
    preview = folder / ".lapse" / "preview"
    preview.mkdir()
    (preview / "F000.jpg").write_bytes(b"x")
    (folder / "F100.ARW").write_bytes(b"")
    assert session._count(preview, ui_session._previews) == 0  # remembered, not listed
    session.running = 6
    session._end()
    assert session._count(preview, ui_session._previews) == 1
    assert session._frame_count() == COUNT + 1


def test_the_end_of_step_1_shows_the_new_photo_count_in_the_caption(rig, tmp_path):
    folder = make_folder(tmp_path, "a", COUNT)
    session = rig.session
    assert session.load_folder(folder)
    (folder / "F100.ARW").write_bytes(b"")
    session.state(CONFIG)
    rig.settle()
    assert session._frame_count() == COUNT + 1


def test_the_cursor_clamps_to_the_count_after_a_refresh(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    for i in range(COUNT - 3, COUNT):
        (folder / f"F{i:03d}.ARW").unlink()
    session.refresh_folders()
    session.set_frame(COUNT - 1)
    assert session.frame == COUNT - 4


def test_a_progress_drops_the_preview_count_once_a_second(rig, tmp_path, monkeypatch):
    folder, session = loaded(rig, tmp_path)
    preview = folder / ".lapse" / "preview"
    preview.mkdir()
    session.state(CONFIG)
    (preview / "F000.jpg").write_bytes(b"x")
    session.running, session._run_id = 5, 1
    now = [1e9]
    monkeypatch.setattr(ui_session.time, "monotonic", lambda: now[0])
    session._partial(1, 10)
    assert session._count(preview, ui_session._previews) == 1
    (preview / "F001.jpg").write_bytes(b"x")
    now[0] += 0.5
    session._partial(1, 20)
    assert session._count(preview, ui_session._previews) == 1
    now[0] += 0.6
    session._partial(1, 30)
    assert session._count(preview, ui_session._previews) == 2
    session.running = None


def test_a_held_folder_state_build_lists_no_folder_and_writes_nothing(tmp_path):
    rig = Rig(tmp_path)
    monkeypatch = pytest.MonkeyPatch()
    try:
        folder = prepared(rig, tmp_path)
        with holder(folder, tmp_path):
            assert rig.session.load_folder(folder)
            rig.settle()
            assert rig.session.state(CONFIG)["project"]["held"] is not None
            before = listing(folder)
            counters = Counter(monkeypatch, "list_arw"), Counter(monkeypatch, "_previews")
            few = listings(rig.session, counters, 10)
            many = listings(rig.session, counters, 990)
            assert many == few and sum(many) <= 2
            assert listing(folder) == before
    finally:
        monkeypatch.undo()
        rig.release.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_a_load_that_reconciles_shows_the_new_count_in_its_first_state(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    session.close()
    (folder / "F100.ARW").write_bytes(b"")
    assert session.load_folder(folder)
    rig.settle()
    assert session.state(CONFIG)["project"]["frame_count"] == COUNT + 1
