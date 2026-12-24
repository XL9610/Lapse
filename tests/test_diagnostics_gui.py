"""DIAG-R5 (#292): the key 导出诊断包 of a failure notice opens the list of files, which is saved
where the save dialog says. Run with `--gui`; every file is in a temp folder."""

import logging
import zipfile

import pytest

from lapse import guard, i18n, ui_session
from lapse.core.project_check import InvalidItem
from lapse.lightcraft import LightCraftConfig
from lapse.tasks import QueueDispatcher, TaskScheduler

pytestmark = pytest.mark.gui

CONFIG = LightCraftConfig(cli=None, app=None, missing=())
SHOWN = (
    "(() => { const box = document.querySelector('[data-diagnostics]');"
    " if (box === null) return null; const r = box.getBoundingClientRect();"
    " return {tone: box.querySelector('[data-condition]').dataset.tone,"
    " text: box.querySelector('[data-condition-text]').textContent,"
    " files: Array.from(box.querySelectorAll('[data-files] > div')).map((n) =>"
    " n.firstChild.textContent), focus: document.activeElement === box,"
    " onTop: box.contains(document.elementFromPoint(r.right - 20, r.top + 20))}; })()"
)


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    guard.reset()
    from tests.test_ui_shell import release_windows

    release_windows()


# the text of the notice and its keys against the monitor's screen
PLACES = (
    "(() => { const box = (e) => { const r = e.getBoundingClientRect();"
    " return [r.left, r.top, r.right, r.bottom]; };"
    " const text = document.querySelector('.notice .text'); const range = document.createRange();"
    " range.selectNodeContents(text); text.scrollTop = 1e6;"
    " return {screen: box(document.querySelector('[data-screen]')), text: box(text),"
    " words: box(range), scrolls: text.scrollHeight > text.clientHeight + 1,"
    " keys: Array.from(document.querySelectorAll('.notice button')).map(box)}; })()"
)
OFFER = {"offer": True, "package": None}
LONG_FOLDER = "D:\\Photos\\Timelapse_2026\\Fuji_sunset_from_the_lake_side_after_the_rain\\.lapse"


@pytest.mark.parametrize("code", ["zh", "en"])
@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
@pytest.mark.parametrize("what", ["path", 7, 40])
def test_a_long_failure_notice_can_be_read_and_its_keys_pressed(code, size, what):
    """UI-R11: the keys never squeeze the text or leave the monitor, however long the list is."""
    from tests.test_ui_shell import CONFIGURED, TOOLS, build_state, js_json, open_window

    i18n.set_language(code)
    if what == "path":
        text = i18n.t("notice.not_loaded.elsewhere", folder=LONG_FOLDER)
        notice = {"title": i18n.t("notice.not_loaded.title"), "text": text}
    else:
        reason = i18n.t("check.reason.clip_range")
        items = [InvalidItem("clip_range", f"clip range {i}", 5, "5", reason) for i in range(what)]
        notice = ui_session.damaged_notice(items)
    state = build_state(None, CONFIGURED, notice=notice, diagnostics=OFFER, **TOOLS)
    app, window = open_window(state, size)
    shown = js_json(app, window, PLACES)
    window.close()
    left, top, right, bottom = shown["screen"]
    text, words, keys = shown["text"], shown["words"], shown["keys"]
    assert len(keys) == (2 if what == "path" else 3)
    for box in (text, *keys):
        assert left <= box[0] and top <= box[1] and box[2] <= right and box[3] <= bottom, shown
    assert text[2] - text[0] > 0.35 * (right - left), shown  # a column that can be read
    assert words[2] <= text[2] + 1, shown  # a path does not run into the keys
    assert words[3] <= text[3] + 1, shown  # the last line can be reached
    assert shown["scrolls"] is (what == 40), shown
    for key in keys:
        assert key[1] >= text[3] or key[0] >= text[2], shown


def test_a_failure_notice_leads_to_the_saved_package(tmp_path, caplog):
    from tests.test_ui_shell import click_on, evaluate, js_json, open_window, wait

    data = tmp_path / "shoot" / ".lapse"
    data.mkdir(parents=True)
    (data.parent / "DSC0001.ARW").write_bytes(b"x")
    (data / "project.json").write_text("not JSON", encoding="utf-8")
    scheduler = TaskScheduler(QueueDispatcher())
    session = ui_session.Session(tmp_path / "recent.json", scheduler=scheduler)
    app, window = open_window(session.state(CONFIG))
    window.session.close()
    window.session = session
    key = "document.querySelector('[data-export-diagnostics]') !== null"
    assert not evaluate(app, window, key)
    assert session.load_folder(data.parent)  # shown as damaged (PRJ-R11)
    window.refresh()
    wait(app, 0.4)
    click_on(app, window, "[data-export-diagnostics]")
    wait(app, 0.4)
    shown = js_json(app, window, SHOWN)
    assert shown["files"] == ["about.txt"] and shown["tone"] == "plain" and shown["focus"]
    assert shown["onTop"]  # the notice below it does not cover its corner
    target = tmp_path / "package.zip"
    window.diagnostics_chooser = lambda: ""  # the save dialog was cancelled: nothing changes
    click_on(app, window, "[data-primary]")
    assert js_json(app, window, SHOWN)["tone"] == "plain" and not target.exists()
    window.diagnostics_chooser = lambda: str(target)
    click_on(app, window, "[data-primary]")
    wait(app, 0.3)
    shown = js_json(app, window, SHOWN)
    assert shown["tone"] == "ok" and shown["text"] == str(target)
    assert zipfile.ZipFile(target).namelist() == ["about.txt"]
    click_on(app, window, "[data-cancel]")
    wait(app, 0.3)
    assert js_json(app, window, SHOWN) is None
    with caplog.at_level(logging.ERROR, "lapse.app"):
        evaluate(app, window, "setTimeout(() => { throw new Error('page broke'); }, 0)")
        wait(app, 0.4)
    assert any("page: " in m and "page broke" in m for m in caplog.messages)
    session.close()
    scheduler.shutdown()
