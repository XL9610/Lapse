"""The workbench window: a QWebEngine view of `lapse/web/index.html` (UI-R1, OV-R3).

This module and the tests are the only users of PySide6 for the UI; `lapse.__main__` imports it
only for the `ui` command. The page is a pure function of the JSON state: `MainWindow.push` sends
the state to `window.lapse.setState` and is the single path for state, wired to `state_changed`.
What it sends is `lapse.ui_state.state_payload`: the complete state, or a patch of only what
changed from the state the page holds (progress ticks, played frames). A state pushed before the
page has loaded is kept and sent in full when loading finishes. The web view uses an
off-the-record profile, so Qt writes no cache or cookie file.

The page talks back through a QWebChannel object `bridge` (`Bridge`): dismiss the notice,
`open_diagnostics` (DIAG-R5, for the settings page too), `close_diagnostics`, `save_diagnostics`,
`run_step` / `cancel_step` for the execute key (UI-R15), and `set_level_enabled`,
`set_level_strength`, `set_deflicker_threshold`, `set_deflicker_radius` and
`set_deflicker_strength` for the - / + keys of the step display (UI-R8, UI-R9). `set_frame`,
`set_source`, `set_fps`, `toggle_play` and `step_frame` drive the monitor and the transport
(UI-R5, UI-R22); `set_fps` is `Session.set_export_fps`, the project's one frame rate. `add_key`
and `remove_key` change the key frame of the cursor frame (KF-R2). `set_clip_ends` (the dragged
grips), `set_range_in` and `set_range_out` (step 1's parameters) and `set_range_from_cursor` (I, O
and 用当前帧) change the clip range (UI-R24), all through `Session.set_clip_ends`. `enter_region`,
`leave_region`, `set_region` (the dragged box), `clear_region` and `remeter` are the reference
region's keys and `set_curve` the transition parameter (UI-R25), all through the `Session` setters.
Playback is a `QTimer` of the window (not a page timer) that calls
`Session.tick` every 1000 / export fps ms and stops with the session's play state, the window or the
project. Each setting goes to the matching `Session` setter, which validates it; the state is
pushed again either way, so a refused value snaps back on the page.
Steps run as heavy tasks of a `TaskScheduler` whose dispatcher (`UiDispatcher`) hands every
callback to the UI thread; progress and the end of a run refresh the state through
`Session.on_change`. There is no folder dialog (UI-R21); the open flow, the project lock
(opener `ui`) and the recent list are `lapse.ui_session.Session`, which calls `guard.init` when
a project opens and releases the lock on window close and exit. Closing the window also shuts
down the scheduler it made (bounded wait), drops later results, clears `Session.on_change` and
`deleteLater`s itself, so no worker thread outlives it. `list_folders`, `click_recent`,
`load_folder` and `refresh_folders` are the folder screen's slots (UI-R21): the three with a path
do nothing unless `Session.allowed_folder` accepts it, pass on the known path it returns (never the
page's string), and `click_recent` and `load_folder` push the state whether or not the call was
refused. `run_ui(folder)` loads a photo folder from the command line through
`Session.load_folder`, as a click does; without one the window starts in standby.
The settings page (UI-R26) is `Session.settings_open`: `run_ui` calls `Session.start_setup`, the
page's keys call `open_settings`, `close_settings`, `find_programs`, `use_lightcraft`,
`choose_setting` (a native file or folder dialog of this window), `set_language`,
`set_update_check` and `open_download_page` (LightCraft's own page, in the browser).
A newer Lapse (UI-R27): `run_ui` calls `Session.check_update`, the one use of the network, and the
notice's key calls `open_releases` (Lapse's own page, in the browser).
After every action the whole state is built again; the page keeps no state of its own.
"""

import json
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QObject,
    QResource,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow

from lapse.diagnostics import without_images
from lapse.i18n import t
from lapse.lightcraft import DOWNLOAD_PAGE, lightcraft_config
from lapse.tasks import TaskScheduler
from lapse.ui_session import Session
from lapse.ui_state import state_payload
from lapse.updates import RELEASES

_log = logging.getLogger(__name__)

INDEX = Path(__file__).resolve().parent / "web" / "index.html"
ICON = Path(__file__).resolve().parent / "lapse.ico"
WINDOW_SIZE = (1600, 1000)
MIN_SIZE = (1024, 600)  # fits 1920x1080 at 150 % and more; the page scrolls below 1280x688


def _channel_script() -> QWebEngineScript:
    """Qt's own `qwebchannel.js` (from its resources, no network), injected before the page."""
    resource = QResource(":/qtwebchannel/qwebchannel.js")
    script = QWebEngineScript()
    script.setName("qwebchannel")
    script.setSourceCode(bytes(resource.uncompressedData().data()).decode("utf-8"))
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    return script


def _choose_save_file(window: QMainWindow, start: str) -> str:
    """The export flow's one native dialog (EXP-R2): the system save dialog for an .mp4 path,
    starting at `start`; "" when cancelled."""
    path, _ = QFileDialog.getSaveFileName(
        window, t("dialog.export_title"), start, t("dialog.export_filter")
    )
    if path and not path.lower().endswith(".mp4"):
        path += ".mp4"
    return path


def _choose_diagnostics_file(window: QMainWindow) -> str:
    """The system save dialog for the diagnostics zip (DIAG-R5), on the desktop; "" when
    cancelled."""
    desktop = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
    start = Path(desktop) / time.strftime("lapse-diagnostics-%Y%m%d-%H%M.zip")
    path, _ = QFileDialog.getSaveFileName(
        window, t("dialog.diagnostics_title"), str(start), t("dialog.diagnostics_filter")
    )
    if path and not path.lower().endswith(".zip"):
        path += ".zip"
    return path


class _Page(QWebEnginePage):
    """The page, whose errors go to the log: what its script did not catch and `console.error`."""

    def javaScriptConsoleMessage(self, level, message, line, source) -> None:
        super().javaScriptConsoleMessage(level, message, line, source)
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            _log.error("page: %s (%s:%s)", without_images(message), without_images(source), line)


def _choose_setting(window: QMainWindow, kind: str, start: str) -> str:
    """The settings page's native dialog for `kind` ("lightcraft", "ffmpeg" or "photos"), starting
    at `start`; "" when cancelled."""
    title = t(f"settings.{kind}.dialog")
    if kind == "photos":
        return QFileDialog.getExistingDirectory(window, title, start)
    return QFileDialog.getOpenFileName(window, title, start, t(f"settings.{kind}.filter"))[0]


class UiDispatcher(QObject):
    """`post` may be called from any thread; the callable runs on the thread this was made on."""

    posted = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._closed = False
        self.posted.connect(self._run)

    def post(self, fn) -> None:
        if not self._closed:
            self.posted.emit(fn)

    def close(self) -> None:
        """Drop every post from now on, also those already queued."""
        self._closed = True

    def _run(self, fn) -> None:
        if not self._closed:
            fn()


class Bridge(QObject):
    """What the page may ask for; each call runs the dialog or the flow, then pushes the state."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self._window = window

    @Slot()
    def dismiss_notice(self) -> None:
        QTimer.singleShot(0, self._window, self._window.dismiss_notice)

    @Slot()
    def open_diagnostics(self) -> None:
        QTimer.singleShot(0, self._window, self._window.open_diagnostics)

    @Slot()
    def close_diagnostics(self) -> None:
        QTimer.singleShot(0, self._window, self._window.close_diagnostics)

    @Slot()
    def save_diagnostics(self) -> None:
        QTimer.singleShot(0, self._window, self._window.save_diagnostics)

    @Slot()
    def repair(self) -> None:
        QTimer.singleShot(0, self._window, self._window.repair)

    @Slot(int)
    def run_step(self, step: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.run_step(step))

    @Slot(int)
    def cancel_step(self, step: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.cancel_step(step))

    @Slot(bool)
    def set_level_enabled(self, value: bool) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_level_enabled(value))

    @Slot(float)
    def set_level_strength(self, value: float) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_level_strength(value))

    @Slot(float)
    def set_deflicker_threshold(self, value: float) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_deflicker_threshold(value))

    @Slot(int)
    def set_deflicker_radius(self, value: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_deflicker_radius(value))

    @Slot(float)
    def set_deflicker_strength(self, value: float) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_deflicker_strength(value))

    @Slot(str)
    def set_curve(self, value: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_curve(value))

    @Slot()
    def enter_region(self) -> None:
        QTimer.singleShot(0, self._window, self._window.enter_region)

    @Slot()
    def leave_region(self) -> None:
        QTimer.singleShot(0, self._window, self._window.leave_region)

    @Slot(float, float, float, float)
    def set_region(self, x0: float, y0: float, x1: float, y1: float) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_region(x0, y0, x1, y1))

    @Slot()
    def clear_region(self) -> None:
        QTimer.singleShot(0, self._window, self._window.clear_region)

    @Slot()
    def remeter(self) -> None:
        QTimer.singleShot(0, self._window, self._window.remeter)

    @Slot(int)
    def set_frame(self, frame: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_frame(frame))

    @Slot(str)
    def set_source(self, source: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_source(source))

    @Slot(int)
    def set_fps(self, fps: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_fps(fps))

    @Slot()
    def add_key(self) -> None:
        QTimer.singleShot(0, self._window, self._window.add_key)

    @Slot()
    def remove_key(self) -> None:
        QTimer.singleShot(0, self._window, self._window.remove_key)

    @Slot(int, int)
    def set_clip_ends(self, first: int, last: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_clip_ends(first, last))

    @Slot(int)
    def set_range_in(self, value: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_range_in(value))

    @Slot(int)
    def set_range_out(self, value: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_range_out(value))

    @Slot(str)
    def set_range_from_cursor(self, end: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_range_from_cursor(end))

    @Slot()
    def adopt_suggested_range(self) -> None:
        QTimer.singleShot(0, self._window, self._window.adopt_suggested_range)

    @Slot()
    def adopt_suggested_keyframes(self) -> None:
        QTimer.singleShot(0, self._window, self._window.adopt_suggested_keyframes)

    @Slot()
    def keep_all_frames(self) -> None:
        QTimer.singleShot(0, self._window, self._window.keep_all_frames)

    @Slot()
    def toggle_play(self) -> None:
        QTimer.singleShot(0, self._window, self._window.toggle_play)

    @Slot(int)
    def step_frame(self, delta: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.step_frame(delta))

    # the export dialog (EXP-R2)
    @Slot()
    def open_export(self) -> None:
        QTimer.singleShot(0, self._window, self._window.open_export)

    @Slot()
    def close_export(self) -> None:
        QTimer.singleShot(0, self._window, self._window.close_export)

    @Slot(str)
    def set_export_size(self, size: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.session.set_export_size(size))

    @Slot(str)
    def set_export_aspect(self, aspect: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.session.set_export_aspect(aspect))

    @Slot(float)
    def set_export_crop_position(self, position: float) -> None:
        QTimer.singleShot(
            0, self._window, lambda: self._window.session.set_export_crop_position(position)
        )

    @Slot(int)
    def set_export_fps(self, fps: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.session.set_export_fps(fps))

    @Slot(int)
    def set_export_crf(self, crf: int) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.session.set_export_crf(crf))

    @Slot(str)
    def set_export_engine(self, engine: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.session.set_export_engine(engine))

    @Slot(bool)
    def set_export_deflicker(self, on: bool) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.session.set_export_deflicker(on))

    @Slot()
    def choose_export_output(self) -> None:
        QTimer.singleShot(0, self._window, self._window.choose_export_output)

    @Slot()
    def start_export(self) -> None:
        QTimer.singleShot(0, self._window, self._window.start_export)

    @Slot()
    def clean_export_frames(self) -> None:
        QTimer.singleShot(0, self._window, self._window.clean_export_frames)

    @Slot(str)
    def list_folders(self, path: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.list_folders(path))

    @Slot(str)
    def click_recent(self, path: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.click_recent(path))

    @Slot(str)
    def load_folder(self, path: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.load_folder(path))

    @Slot()
    def refresh_folders(self) -> None:
        QTimer.singleShot(0, self._window, self._window.refresh_folders)

    # the settings page (UI-R26)
    @Slot()
    def open_settings(self) -> None:
        QTimer.singleShot(0, self._window, self._window.open_settings)

    @Slot()
    def close_settings(self) -> None:
        QTimer.singleShot(0, self._window, self._window.close_settings)

    @Slot()
    def find_programs(self) -> None:
        QTimer.singleShot(0, self._window, self._window.find_programs)

    @Slot()
    def use_lightcraft(self) -> None:
        QTimer.singleShot(0, self._window, self._window.use_lightcraft)

    @Slot(str)
    def choose_setting(self, kind: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.choose_setting(kind))

    @Slot(str)
    def set_language(self, code: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_language(code))

    @Slot()
    def open_download_page(self) -> None:
        QTimer.singleShot(0, self._window, lambda: QDesktopServices.openUrl(QUrl(DOWNLOAD_PAGE)))

    # a newer Lapse (UI-R27)
    @Slot(str)
    def set_update_check(self, value: str) -> None:
        QTimer.singleShot(0, self._window, lambda: self._window.set_update_check(value))

    @Slot()
    def open_releases(self) -> None:
        QTimer.singleShot(0, self._window, lambda: QDesktopServices.openUrl(QUrl(RELEASES)))


class MainWindow(QMainWindow):
    state_changed = Signal(dict)

    def __init__(self, session: Session | None = None) -> None:
        super().__init__()
        self._dispatcher = UiDispatcher(self)
        self._scheduler = TaskScheduler(self._dispatcher) if session is None else None
        self.session = Session(scheduler=self._scheduler) if session is None else session
        self.session.on_change = self.refresh
        self.setWindowTitle("Lapse")
        self.setMinimumSize(*MIN_SIZE)
        self.resize(*WINDOW_SIZE)
        self._profile = QWebEngineProfile(QApplication.instance())
        self._page = _Page(self._profile, self)
        self._page.renderProcessTerminated.connect(
            lambda status, code: _log.error("the page process ended: %s, exit %s", status, code)
        )
        self._page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
        )
        self._page.scripts().insert(_channel_script())
        self._channel = QWebChannel(self)
        self._channel.registerObject("bridge", Bridge(self))
        self._page.setWebChannel(self._channel)
        self.view = QWebEngineView(self)
        self.view.setPage(self._page)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setCentralWidget(self.view)
        # returns the chosen output path or "" (a test replaces it, no native dialog opens)
        self.export_chooser: Callable[[str], str] = lambda start: _choose_save_file(self, start)
        self.diagnostics_chooser: Callable[[], str] = lambda: _choose_diagnostics_file(self)
        # returns the file or folder chosen on the settings page or "" (a test replaces it)
        self.setting_chooser: Callable[[str, str], str] = lambda kind, start: _choose_setting(
            self, kind, start
        )
        self._state: dict[str, Any] | None = None
        self._sent: dict[str, Any] | None = None
        self._loaded = False
        self._ticker = QTimer(self)
        self._ticker.setTimerType(Qt.TimerType.PreciseTimer)
        self._ticker.timeout.connect(self.tick)
        self.view.loadFinished.connect(self._on_loaded)
        self.state_changed.connect(self.push)
        self.view.load(QUrl.fromLocalFile(str(INDEX)))

    def push(self, state: dict[str, Any]) -> None:
        """Send the state to the page; kept and sent after loading if it is not up yet."""
        self._state = state
        if self._loaded:
            self._send()

    def refresh(self) -> None:
        self._sync_ticker()
        self.state_changed.emit(self.session.state(lightcraft_config()))

    def _sync_ticker(self) -> None:
        """Run the playback timer while the session plays; a running timer is left alone so a state
        push never delays the next tick."""
        if not self.session.playing:
            self._ticker.stop()
            return
        interval = round(1000 / self.session.export_fps)
        if not self._ticker.isActive() or self._ticker.interval() != interval:
            self._ticker.start(interval)

    def tick(self) -> None:
        self.session.tick()
        if not self.session.playing:
            self._ticker.stop()

    def dismiss_notice(self) -> None:
        self.session.dismiss()
        self.refresh()

    def open_diagnostics(self) -> None:
        self.session.open_diagnostics()
        self.refresh()

    def close_diagnostics(self) -> None:
        self.session.close_diagnostics()
        self.refresh()

    def save_diagnostics(self) -> None:
        path = self.diagnostics_chooser()
        if path:
            self.session.save_diagnostics(path)
            self.refresh()

    def repair(self) -> None:
        self.session.repair()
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

    def set_curve(self, value: str) -> None:
        self.session.set_curve(value)
        self.refresh()

    def enter_region(self) -> None:
        self.session.enter_region()
        self.refresh()

    def leave_region(self) -> None:
        self.session.leave_region()
        self.refresh()

    def set_region(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.session.set_region((x0, y0, x1, y1))
        self.refresh()

    def clear_region(self) -> None:
        self.session.clear_region()
        self.refresh()

    def remeter(self) -> None:
        self.session.remeter()
        self.refresh()

    def set_frame(self, frame: int) -> None:
        self.session.set_frame(frame)

    def set_source(self, source: str) -> None:
        self.session.set_source(source)

    def set_fps(self, fps: int) -> None:
        self.session.set_export_fps(fps)

    def add_key(self) -> None:
        self.session.add_key()
        self.refresh()

    def remove_key(self) -> None:
        self.session.remove_key()
        self.refresh()

    def set_clip_ends(self, first: int, last: int) -> None:
        self.session.set_clip_ends(first, last)
        self.refresh()

    def set_range_in(self, value: int) -> None:
        self.session.set_range_in(value)
        self.refresh()

    def set_range_out(self, value: int) -> None:
        self.session.set_range_out(value)
        self.refresh()

    def set_range_from_cursor(self, end: str) -> None:
        self.session.set_range_from_cursor(end)
        self.refresh()

    def adopt_suggested_range(self) -> None:
        self.session.adopt_suggested_range()
        self.refresh()

    def adopt_suggested_keyframes(self) -> None:
        self.session.adopt_suggested_keyframes()
        self.refresh()

    def keep_all_frames(self) -> None:
        self.session.keep_all_frames()
        self.refresh()

    def toggle_play(self) -> None:
        self.session.toggle_play()

    def step_frame(self, delta: int) -> None:
        self.session.step(delta)

    def open_export(self) -> None:
        self.session.open_export()

    def close_export(self) -> None:
        self.session.close_export()

    def choose_export_output(self) -> None:
        """EXP-R2: the chooser starts at the current output; a cancelled one changes nothing."""
        project = None if self._state is None else self._state["project"]
        if project is None or project["export"]["locked"]:
            return
        path = self.export_chooser(project["export_output"]["path"])
        if path:
            self.session.set_export_output(path)

    def start_export(self) -> None:
        self.session.start_export()
        self.refresh()

    def clean_export_frames(self) -> None:
        self.session.clean_export_frames()

    # The folder slots act only on a path the session itself listed (root, a row, a recent entry);
    # any other string is ignored before it is resolved or opened (UI-R21).
    # What reaches the session is the known path `allowed_folder` returns, never the page's string.
    def list_folders(self, path: str) -> None:
        known = self.session.allowed_folder(path)
        if known is not None:
            self.session.list_folders(known)

    def click_recent(self, path: str) -> None:
        known = self.session.allowed_folder(path)
        if known is not None:
            self.session.click_recent(known)
        self.refresh()

    def load_folder(self, path: str) -> None:
        known = self.session.allowed_folder(path)
        if known is not None:
            self.session.load_folder(known)
        self.refresh()

    def refresh_folders(self) -> None:
        self.session.refresh_folders()

    def open_settings(self) -> None:
        self.session.open_settings()
        self.refresh()

    def close_settings(self) -> None:
        self.session.close_settings()
        self.refresh()

    def find_programs(self) -> None:
        self.session.check_programs()
        self.refresh()

    def use_lightcraft(self) -> None:
        self.session.use_lightcraft()
        self.refresh()

    def choose_setting(self, kind: str) -> None:
        """The dialog starts where the shown path is; a cancelled one changes nothing."""
        page = None if self._state is None else self._state.get("settings")
        row = next((r for r in page["rows"] if r["id"] == kind), None) if page else None
        if row is None or not row["enabled"]:
            return
        chosen = self.setting_chooser(kind, next(iter(row["paths"]), ""))
        if not chosen:
            return
        if kind == "photos":
            self.session.set_photos_root(chosen)
        else:
            self.session.check_programs((kind, chosen))
        self.refresh()

    def set_language(self, code: str) -> None:
        self.session.set_language(code)
        self.refresh()

    def set_update_check(self, value: str) -> None:
        self.session.set_update_check(value)
        self.refresh()

    def closeEvent(self, event) -> None:
        """Stop the ticker, close the session, then shut down the scheduler this window made (an
        injected session keeps its own); later results are dropped and the session no longer calls
        back into the window. Safe to repeat."""
        self._ticker.stop()
        self.session.close()
        if self._scheduler is not None:
            self._scheduler.shutdown()
        self._dispatcher.close()
        self.session.on_change = None
        super().closeEvent(event)
        self.deleteLater()

    def _send(self) -> None:
        text = state_payload(self._sent, self._state)
        self._sent = self._state
        self._page.runJavaScript(f"window.lapse.setState({json.dumps(text)})")

    def _on_loaded(self, ok: bool) -> None:
        self._loaded, self._sent = ok, None
        if ok and self._state is not None:
            self._send()


def run_ui(folder: Path | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setWindowIcon(QIcon(str(ICON)))
    window = MainWindow()
    app.aboutToQuit.connect(window.session.close)
    if folder is not None:
        window.session.load_folder(folder)
    window.session.start_setup()
    window.session.check_update()
    window.refresh()
    room = window.screen().availableSize()
    if room.width() <= WINDOW_SIZE[0] or room.height() <= WINDOW_SIZE[1]:
        window.resize(room * 0.9)  # what Restore gives
        window.showMaximized()  # the frame of a normal window would reach outside a small screen
    else:
        window.show()
    try:
        return app.exec()
    finally:
        window.session.close()
