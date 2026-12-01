"""UI-R22 (#248): the play row's 24 / 25 / 30 keys are the project's export fps. Run with `--gui`;
the folder, project and recent list are in a temp folder."""

import pytest

from lapse import guard
from lapse.lightcraft import LightCraftConfig
from tests.test_load_folder import Rig, make_folder

pytestmark = pytest.mark.gui

CONFIG = LightCraftConfig(cli=None, app=None, missing=())
KEYS = (
    "Object.fromEntries(Array.from(document.querySelectorAll('[data-transport^=fps-]'))"
    ".map(e => [e.dataset.transport,"
    " [e.getAttribute('aria-disabled'), e.getAttribute('aria-pressed')]]))"
)
DIALOG_FPS = (
    "Array.from(document.querySelectorAll('[data-option=fps]'))"
    ".filter(e => e.getAttribute('aria-pressed') === 'true').map(e => e.dataset.value)"
)


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    guard.reset()
    from tests.test_ui_shell import release_windows

    release_windows()


def open_session_window(tmp_path):
    from tests.test_ui_shell import open_window

    rig = Rig(tmp_path)  # a temp recent file; no file under the user's home is touched
    session = rig.session
    assert session.load_folder(make_folder(tmp_path, "a", 60))
    rig.settle()
    app, window = open_window(session.state(CONFIG))
    window.session.close()
    window.session = session
    session.on_change = window.refresh
    window.refresh()
    return rig, app, window


def test_the_keys_are_the_export_fps_and_clicking_one_changes_the_dialog(tmp_path):
    from tests.test_ui_shell import evaluate, js_json, wait

    rig, app, window = open_session_window(tmp_path)
    wait(app, 0.4)
    assert js_json(app, window, KEYS) == {
        "fps-24": ["false", "false"],
        "fps-25": ["false", "false"],
        "fps-30": ["false", "true"],
    }
    assert window.session.set_export_fps(25)
    wait(app, 0.4)
    assert js_json(app, window, KEYS)["fps-25"] == ["false", "true"]
    evaluate(app, window, "document.querySelector('[data-transport=fps-24]').click()")
    wait(app, 0.6)
    assert window.session.project.export.fps == 24
    assert js_json(app, window, KEYS)["fps-24"] == ["false", "true"]
    assert window.session.open_export()
    wait(app, 0.5)
    assert js_json(app, window, DIALOG_FPS) == ["24"]
    rig.session.close()
    rig.scheduler.shutdown()


def test_the_keys_are_disabled_with_the_reason_tip_when_the_rate_cannot_change(tmp_path):
    from tests.test_ui_shell import evaluate, js_json, tip_after, wait

    rig, app, window = open_session_window(tmp_path)
    window.session.browse_only = True
    window.refresh()
    wait(app, 0.4)
    keys = js_json(app, window, KEYS)
    assert all(disabled == "true" for disabled, _ in keys.values())
    assert keys["fps-30"][1] == "true"
    calls: list = []
    window.set_fps = lambda n: calls.append(n)
    evaluate(app, window, "document.querySelector('[data-transport=fps-24]').click()")
    wait(app, 0.4)
    assert calls == []
    shown = tip_after(app, window, "[data-transport=fps-24]")
    assert shown["what"] == "成片帧率，播放也按它走"
    assert shown["state"] == "只能浏览" and shown["stateAlert"] == "true"
    rig.session.close()
    rig.scheduler.shutdown()


def test_the_keys_are_disabled_in_standby():
    from lapse.ui_state import build_state
    from tests.test_ui_shell import js_json, open_window

    app, window = open_window(build_state(None, CONFIG))
    assert all(d == "true" for d, _ in js_json(app, window, KEYS).values())


def test_changing_the_rate_while_playing_keeps_playing_and_restarts_the_timer(tmp_path):
    from tests.test_ui_shell import wait

    rig, app, window = open_session_window(tmp_path)
    assert window.session.set_frame(0) and window.session.play()
    window.refresh()
    assert window._ticker.interval() == round(1000 / 30)
    assert window.session.set_export_fps(24)
    wait(app, 0.4)
    assert window.session.playing and window._ticker.interval() == round(1000 / 24)
    rig.session.close()
    rig.scheduler.shutdown()
