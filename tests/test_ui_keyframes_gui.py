"""WF-R6a, UI-R15 (#218): the page draws the orange 采用建议关键帧 key of step 2 and pressing
it adds key frames. Run with `--gui`; the folder, project and recent list are in a temp folder."""

import pytest

from lapse import guard
from lapse.lightcraft import LightCraftConfig
from tests.test_load_folder import Rig, make_folder

pytestmark = pytest.mark.gui

CONFIG = LightCraftConfig(cli=None, app=None, missing=())
EXECUTE = (
    "(() => { const e = document.querySelector('[data-execute]');"
    " return {label: e.querySelector('.label').textContent, style: e.dataset.style,"
    " action: e.dataset.action}; })()"
)


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    guard.reset()
    from tests.test_ui_shell import release_windows

    release_windows()


def test_the_adopt_key_is_orange_and_pressing_it_adds_key_frames(tmp_path):
    from tests.test_ui_shell import evaluate, js_json, open_window, wait

    rig = Rig(tmp_path)  # a temp recent file; no file under the user's home is touched
    folder = make_folder(tmp_path, "a", 60)
    session = rig.session
    assert session.load_folder(folder)
    rig.settle()
    assert session.project.keyframes == {}
    app, window = open_window(session.state(CONFIG))
    window.session.close()
    window.session = session
    session.on_change = window.refresh
    evaluate(app, window, "document.querySelector('[data-step=\"2\"]').click()")
    wait(app, 0.4)
    shown = js_json(app, window, EXECUTE)
    assert shown == {"label": "采用建议关键帧", "style": "orange", "action": "adopt_keys"}
    evaluate(app, window, "document.querySelector('[data-execute]').click()")
    wait(app, 0.8)
    rig.dispatcher.drain()
    assert session.project.keyframes
    wait(app, 0.5)
    after = js_json(app, window, EXECUTE)
    assert after["label"] == "—" and after["style"] != "orange"
    rig.session.close()
    rig.scheduler.shutdown()
