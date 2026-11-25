"""The workbench window: a QWebEngine view of `lapse/web/index.html` (UI-R1, OV-R3).

This module and the tests are the only users of PySide6 for the UI; `lapse.__main__` imports it
only for the `ui` command. The page is a pure function of the JSON state: `MainWindow.push` sends
the whole state (`lapse.ui_state.state_json`) to `window.lapse.setState` and is the single path
for state, wired to `state_changed`. A state pushed before the page has loaded is kept and sent
when loading finishes. The web view uses an off-the-record profile, so Qt writes no cache or
cookie file; the shell opens no project and does not call `guard.init`.
"""

import json
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl, Signal
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow

from lapse.lightcraft import lightcraft_config
from lapse.ui_state import build_state, state_json

INDEX = Path(__file__).resolve().parent / "web" / "index.html"
WINDOW_SIZE = (1600, 1000)


class MainWindow(QMainWindow):
    state_changed = Signal(dict)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Lapse")
        self.resize(*WINDOW_SIZE)
        self._profile = QWebEngineProfile(QApplication.instance())
        self._page = QWebEnginePage(self._profile, self)
        self._page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
        )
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

    def _send(self) -> None:
        self._page.runJavaScript(f"window.lapse.setState({json.dumps(self._text)})")

    def _on_loaded(self, ok: bool) -> None:
        self._loaded = ok
        if ok and self._text is not None:
            self._send()


def run_ui() -> int:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    window = MainWindow()
    window.state_changed.emit(build_state(None, lightcraft_config()))
    window.show()
    return app.exec()
