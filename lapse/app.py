"""The workbench window: a QWebEngine view of `lapse/web/index.html` (UI-R1, OV-R3).

This module and the tests are the only users of PySide6 for the UI; `lapse.__main__` imports it
only for the `ui` command. The page is a pure function of the JSON state: `MainWindow.push` sends
the whole state (`lapse.ui_state.state_json`) to `window.lapse.setState` and is the single path
for state, wired to `state_changed`. A state pushed before the page has loaded is kept and sent
when loading finishes. The web view uses an off-the-record profile, so Qt writes no cache or
cookie file.

The page talks back through a QWebChannel object `bridge` (`Bridge`): new, open, open a recent
entry, dismiss the notice, and `run_step` / `cancel_step` for the step card's button (UI-R15),
and `set_level_enabled`, `set_level_strength`, `set_deflicker_threshold`, `set_deflicker_radius`
and `set_deflicker_strength` for the card controls (UI-R8, UI-R9). Each setting goes to the
matching `Session` setter, which validates it; the state is pushed again either way, so a refused
value snaps back on the page.
Steps run as heavy tasks of a `TaskScheduler` whose dispatcher (`UiDispatcher`) hands every
callback to the UI thread; progress and the end of a run refresh the state through
`Session.on_change`. The folder dialogs live here; the open flow, the project lock
(opener `ui`) and the recent list are `lapse.ui_session.Session`, which calls `guard.init` when
a project opens and releases the lock on window close and exit. After every action the whole
state is pushed again; the page keeps no state of its own.
"""

import json
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QResource, QTimer, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow

from lapse.lightcraft import lightcraft_config
from lapse.tasks import TaskScheduler
from lapse.ui_session import Session
from lapse.ui_state import state_json

INDEX = Path(__file__).resolve().parent / "web" / "index.html"
WINDOW_SIZE = (1600, 1000)
MIN_SIZE = (1440, 900)


def _channel_script() -> QWebEngineScript:
    """Qt's own `qwebchannel.js` (from its resources, no network), injected before the page."""
    resource = QResource(":/qtwebchannel/qwebchannel.js")
    script = QWebEngineScript()
    script.setName("qwebchannel")
    script.setSourceCode(bytes(resource.uncompressedData().data()).decode("utf-8"))
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    return script


class UiDispatcher(QObject):
    """`post` may be called from any thread; the callable runs on the thread this was made on."""

    posted = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.posted.connect(lambda fn: fn())

    def post(self, fn) -> None:
        self.posted.emit(fn)


class Bridge(QObject):
    """What the page may ask for; each call runs the dialog or the flow, then pushes the state."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self._window = window

    @Slot()
    def new_project(self) -> None:
        QTimer.singleShot(0, self._window.new_project)

    @Slot()
    def open_project(self) -> None:
        QTimer.singleShot(0, self._window.open_project)

    @Slot(str)
    def open_recent(self, path: str) -> None:
        QTimer.singleShot(0, lambda: self._window.open_path(path))

    @Slot()
    def dismiss_notice(self) -> None:
        QTimer.singleShot(0, self._window.dismiss_notice)

    @Slot(int)
    def run_step(self, step: int) -> None:
        QTimer.singleShot(0, lambda: self._window.run_step(step))

    @Slot(int)
    def cancel_step(self, step: int) -> None:
        QTimer.singleShot(0, lambda: self._window.cancel_step(step))

    @Slot(bool)
    def set_level_enabled(self, value: bool) -> None:
        QTimer.singleShot(0, lambda: self._window.set_level_enabled(value))

    @Slot(float)
    def set_level_strength(self, value: float) -> None:
        QTimer.singleShot(0, lambda: self._window.set_level_strength(value))

    @Slot(float)
    def set_deflicker_threshold(self, value: float) -> None:
        QTimer.singleShot(0, lambda: self._window.set_deflicker_threshold(value))

    @Slot(int)
    def set_deflicker_radius(self, value: int) -> None:
        QTimer.singleShot(0, lambda: self._window.set_deflicker_radius(value))

    @Slot(float)
    def set_deflicker_strength(self, value: float) -> None:
        QTimer.singleShot(0, lambda: self._window.set_deflicker_strength(value))

    @Slot(int)
    def set_frame(self, frame: int) -> None:
        QTimer.singleShot(0, lambda: self._window.set_frame(frame))


class MainWindow(QMainWindow):
    state_changed = Signal(dict)

    def __init__(self, session: Session | None = None) -> None:
        super().__init__()
        self._dispatcher = UiDispatcher()
        self.session = (
            Session(scheduler=TaskScheduler(self._dispatcher)) if session is None else session
        )
        self.session.on_change = self.refresh
        self.setWindowTitle("Lapse")
        self.setMinimumSize(*MIN_SIZE)
        self.resize(*WINDOW_SIZE)
        self._profile = QWebEngineProfile(QApplication.instance())
        self._page = QWebEnginePage(self._profile, self)
        self._page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
        )
        self._page.scripts().insert(_channel_script())
        self._channel = QWebChannel(self)
        self._channel.registerObject("bridge", Bridge(self))
        self._page.setWebChannel(self._channel)
        self.view = QWebEngineView(self)
        self.view.setPage(self._page)
        self.setCentralWidget(self.view)
        self._text: str | None = None
        self._loaded = False
        self.view.loadFinished.connect(self._on_loaded)
        self.state_changed.connect(self.push)
        self.view.load(QUrl.fromLocalFile(str(INDEX)))

    def push(self, state: dict[str, Any]) -> None:
        """Send the complete state to the page; kept and sent after loading if it is not up yet."""
        self._text = state_json(state)
        if self._loaded:
            self._send()

    def refresh(self) -> None:
        self.state_changed.emit(self.session.state(lightcraft_config()))

    def new_project(self) -> None:
        footage = QFileDialog.getExistingDirectory(self, "选择素材文件夹")
        if footage:
            project_dir = QFileDialog.getExistingDirectory(self, "选择项目文件夹")
            if project_dir:
                self.session.create(footage, project_dir)
        self.refresh()

    def open_project(self) -> None:
        project_dir = QFileDialog.getExistingDirectory(self, "选择项目文件夹")
        if project_dir:
            self.session.open_dir(project_dir)
            self.refresh()

    def open_path(self, path: str) -> None:
        self.session.open_dir(path)
        self.refresh()

    def dismiss_notice(self) -> None:
        self.session.dismiss()
        self.refresh()

    def run_step(self, step: int) -> None:
        if self.session.run_step(step):
            self.refresh()

    def cancel_step(self, step: int) -> None:
        if self.session.cancel_step(step):
            self.refresh()

    def set_level_enabled(self, value: bool) -> None:
        self.session.set_level_enabled(value)
        self.refresh()

    def set_level_strength(self, value: float) -> None:
        self.session.set_level_strength(value)
        self.refresh()

    def set_deflicker_threshold(self, value: float) -> None:
        self.session.set_deflicker_threshold(value)
        self.refresh()

    def set_deflicker_radius(self, value: int) -> None:
        self.session.set_deflicker_radius(value)
        self.refresh()

    def set_deflicker_strength(self, value: float) -> None:
        self.session.set_deflicker_strength(value)
        self.refresh()

    def set_frame(self, frame: int) -> None:
        self.session.set_frame(frame)
        self.refresh()

    def closeEvent(self, event) -> None:
        self.session.close()
        super().closeEvent(event)

    def _send(self) -> None:
        self._page.runJavaScript(f"window.lapse.setState({json.dumps(self._text)})")

    def _on_loaded(self, ok: bool) -> None:
        self._loaded = ok
        if ok and self._text is not None:
            self._send()


def run_ui() -> int:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    window = MainWindow()
    app.aboutToQuit.connect(window.session.close)
    window.refresh()
    window.show()
    try:
        return app.exec()
    finally:
        window.session.close()
