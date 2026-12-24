"""UI-R26, UI-AC27: the settings page in the real window: its texts fit, its keys call their
slots, Esc closes it and Tab stays inside. Run with `--gui`."""

from pathlib import Path

import pytest

from lapse import env, i18n, settings, updates
from lapse.lightcraft import EXPECTED_VERSION, VersionCheck
from lapse.ui_session import update_notice
from tests.test_i18n_gui import CUT
from tests.test_ui_shell import (
    ORANGE,
    evaluate,
    js_json,
    open_window,
    push,
    release_windows,
    state_of,
    viewport_or_skip,
    wait,
    wait_for,
)

pytestmark = pytest.mark.gui


@pytest.fixture(autouse=True)
def no_variables(monkeypatch):
    """A machine without `.env.local`: nothing on the page is locked. Every window is closed."""
    for var in (*env.SETTINGS, "LAPSE_LANG"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("lapse.ui_state.load_env_local", lambda *a, **k: None)
    yield
    release_windows()


def programs(state: str = "ok", version: str | None = EXPECTED_VERSION, **changes):
    folder = Path("x") / "ArtCraft" / "LightCraft"
    known = {
        "cli": str(folder / "lightcraft-cli.exe"),
        "app": str(folder / "lightcraft.exe"),
        "check": VersionCheck(state, version, "" if state == "ok" else "LightCraft 0.30.0 " * 8),
        "lenses": 0,
        "ffmpeg": str(Path("x") / ("long_folder_name_" * 8) / "ffmpeg.exe"),
        "ffmpeg_version": "2025-06-08-git-5fea5e3e11-full_build-www.gyan.dev",
    }
    return settings.Programs(**(known | changes))


def states() -> list[dict]:
    """The page while it looks, with everything found, nothing found, a wrong version, a program
    that does not run, a refused file, and later as the settings page."""
    found = [
        (None, True),
        (programs(), False),
        (settings.Programs(), False),
        (programs("warning", "0.30.0"), False),
        (programs("warning", None), False),
        (programs(refused=("x" * 20, "word " * 40)), False),
        (programs(confirmed=True, lenses=1568), False),
    ]
    root = Path("y") / ("photos_" * 14)
    return [
        state_of(None) | {"settings": settings.settings_state(item, busy, root)}
        for item, busy in found
    ]


# every text inside the plate: not cut (paths are, on their left, on purpose), inside the plate,
# keys on one line, and no two pieces of text or keys over each other
MEASURE = """(() => {
  /*CUT*/
  const plate = document.querySelector('[data-settings]');
  const box = plate.getBoundingClientRect();
  const out = [];
  const panel = document.querySelector('[data-panel]').getBoundingClientRect();
  if (box.bottom > panel.bottom || box.top < panel.top) out.push('the plate leaves the window');
  const parts = Array.from(plate.querySelectorAll(
    'button, .paths, .note, .name, .reason, .condition'));
  const rects = parts.map((e) => e.getBoundingClientRect());
  parts.forEach((e, i) => {
    const r = rects[i];
    const text = e.textContent.slice(0, 30);
    if (r.left < box.left - 0.5 || r.right > box.right + 0.5 || r.bottom > box.bottom + 0.5)
      out.push('outside: ' + text);
    if (e.tagName === 'BUTTON' && cut(e)) out.push('cut: ' + text);
    parts.forEach((o, j) => {
      if (j <= i || e.contains(o) || o.contains(e)) return;
      const q = rects[j];
      if (r.left < q.right - 0.5 && q.left < r.right - 0.5 && r.top < q.bottom - 0.5
          && q.top < r.bottom - 0.5)
        out.push('overlap: ' + text + ' / ' + o.textContent.slice(0, 30));
    });
  });
  return out;
})()""".replace("/*CUT*/", CUT)


@pytest.mark.parametrize("code", ["zh", "en"])
@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_the_page_fits_in_every_state(code, size):
    i18n.set_language(code)
    shown = states()
    app, window = open_window(shown[0], size)
    viewport_or_skip(app, window, size)
    bad = []
    for number, state in enumerate(shown):
        push(app, window, state)
        bad += [f"state {number}: {found}" for found in js_json(app, window, MEASURE)]
        orange = "document.querySelectorAll('[data-settings] .key.go').length"
        if evaluate(app, window, orange) > 1:
            bad.append(f"state {number}: more than one orange key")
    assert bad == []
    push(app, window, state_of(None) | {"settings": None})
    assert evaluate(app, window, "document.querySelectorAll('[data-settings]').length") == 0
    assert js_json(app, window, ORANGE) == 0


def test_the_keys_call_their_slots_and_the_page_owns_the_keyboard():
    app, window = open_window(state_of(None) | {"settings": None})
    calls: list = []
    for name in ("open_settings", "close_settings", "find_programs", "use_lightcraft"):
        setattr(window, name, lambda name=name: calls.append(name))
    window.choose_setting = lambda kind: calls.append(("choose", kind))
    window.set_language = lambda code: calls.append(("language", code))
    window.set_update_check = lambda value: calls.append(("updates", value))

    def press(selector: str) -> None:
        evaluate(app, window, f"document.querySelector('{selector}').click()")
        wait(app, 0.3)

    press("[data-settings-key]")
    push(app, window, states()[1])
    assert evaluate(app, window, "document.activeElement.dataset.settings") == ""
    assert evaluate(app, window, "document.querySelector('[data-workbench]').inert") is True
    for selector in (
        '[data-choose="lightcraft"]',
        '[data-choose="ffmpeg"]',
        '[data-choose="photos"]',
        '[data-language="en"]',
        '[data-updates="off"]',
        "[data-search]",
        "[data-use]",
        "[data-close]",
    ):
        press(selector)
    key = "window.dispatchEvent(new KeyboardEvent('keydown', {key: '%s', bubbles: true}))"
    evaluate(app, window, "document.querySelector('[data-use]').focus()")
    evaluate(app, window, "document.activeElement." + (key % "Tab").removeprefix("window."))
    assert evaluate(app, window, "document.activeElement.dataset.choose") == "lightcraft"
    evaluate(app, window, "document.activeElement." + (key % "Escape").removeprefix("window."))
    wait(app, 0.3)
    assert calls == [
        "open_settings",
        ("choose", "lightcraft"),
        ("choose", "ffmpeg"),
        ("choose", "photos"),
        ("language", "en"),
        ("updates", "off"),
        "find_programs",
        "use_lightcraft",
        "close_settings",
        "close_settings",
    ]


NOTICE = """(() => {
  /*CUT*/
  const notice = document.querySelector('.notice');
  const box = notice.getBoundingClientRect();
  const parts = Array.from(notice.querySelectorAll('.title, .text, button'));
  return {
    keys: Array.from(notice.querySelectorAll('button')).map((e) => e.textContent),
    lamp: notice.querySelector('[data-lamp]').dataset.lamp,
    border: getComputedStyle(notice).boxShadow,
    bad: parts.filter((e) => { const r = e.getBoundingClientRect();
      return r.right > box.right || r.bottom > box.bottom || (e.tagName === 'BUTTON' && cut(e)); })
      .map((e) => e.textContent),
  };
})()""".replace("/*CUT*/", CUT)


@pytest.mark.parametrize("code", ["zh", "en"])
def test_the_notice_of_a_newer_lapse_is_quiet_and_opens_the_page(code, monkeypatch):
    """UI-R27, UI-AC29: no amber, no orange key, and the key opens the one fixed page."""
    from PySide6.QtGui import QDesktopServices

    i18n.set_language(code)
    opened: list[str] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    app, window = open_window(state_of(None, notice=update_notice("10.20.30")), (1440, 900))
    info = js_json(app, window, NOTICE)
    assert info["keys"] == {"zh": ["打开下载页", "关闭"], "en": ["Download page", "Close"]}[code]
    assert info["lamp"] == "green" and "rgb(93, 123, 103)" in info["border"] and info["bad"] == []
    assert js_json(app, window, ORANGE) == 0
    evaluate(app, window, "document.querySelector('.notice .releases').click()")
    wait_for(app, lambda: opened)
    assert opened == [updates.RELEASES]


def test_the_window_stores_what_its_dialogs_return(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "look", lambda picked=None: programs(refused=picked))
    monkeypatch.setattr(i18n, "settings_file", lambda: Path.home() / ".lapse" / "settings.json")
    app, window = open_window(state_of(None) | {"settings": None})
    asked: list = []
    window.setting_chooser = lambda kind, start: asked.append(kind) or str(tmp_path)
    window.open_settings()
    wait(app, 0.5)
    window.choose_setting("photos")
    assert i18n.read_settings() == {"photos_dir": str(tmp_path)}
    window.choose_setting("ffmpeg")
    wait(app, 0.5)
    assert window.session.programs.refused == ("ffmpeg", str(tmp_path))
    window.setting_chooser = lambda kind, start: ""
    window.choose_setting("lightcraft")  # cancelled: nothing is looked up
    window.choose_setting("anything else")
    assert not window.session.looking and asked == ["photos", "ffmpeg"]
