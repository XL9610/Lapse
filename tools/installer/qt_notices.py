"""Collect the notices of the third-party code inside Qt and Qt WebEngine (Chromium) from the Qt
documentation into `licenses/Qt-third-party.txt`. The PySide6 wheels do not carry them.

    uv run python tools/installer/qt_notices.py

Run it after a PySide6 update; the build refuses a file made for another version.
"""

import re
import sys
import urllib.request
from html.parser import HTMLParser
from importlib.metadata import version
from pathlib import Path

from lapse import guard

ROOT = Path(__file__).resolve().parents[2]
TARGET = Path(__file__).with_name("licenses") / "Qt-third-party.txt"
LISTS = (
    ("https://doc.qt.io/qt-6/", "licenses-used-in-qt.html", r"qt\w*-attribution-[\w.-]+\.html"),
    ("https://doc.qt.io/qtwebengine/", "qtwebengine-licensing.html", r"qtwebengine-3rd[\w.-]+"),
)


class Text(HTMLParser):
    """The text of the page's main part, one line per block, `pre` kept as it is."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs) -> None:
        if tag in ("p", "h1", "h2", "h3", "li", "tr", "pre", "br"):
            self.parts.append("\n")
        self.parts += [f"{value} " for name, value in attrs if name == "href" and "://" in value]

    def handle_endtag(self, tag) -> None:
        if tag in ("p", "h1", "h2", "h3", "pre"):
            self.parts.append("\n")

    def handle_data(self, data) -> None:
        self.parts.append(data)


def get(url: str) -> str:
    with urllib.request.urlopen(url, timeout=60) as reply:
        return reply.read().decode("utf-8")


def main() -> int:
    notices = [
        f"PySide6 {version('PySide6')}",
        "Third-party code inside Qt and Qt WebEngine (Chromium), from the Qt documentation.",
    ]
    for base, page, pattern in LISTS:
        listing = get(base + page)
        title = re.search(r"<title>(.*?)</title>", listing).group(1)
        links = sorted(set(re.findall(rf'href="({pattern})"', listing)))
        print(title, len(links))
        if len(links) < 50:
            sys.exit(f"{base + page}: only {len(links)} notices found, has the page changed?")
        notices.append(f"{'=' * 78}\n{title}\n{base + page}")
        for link in links:
            body = get(base + link).split('<div class="context">', 1)[1].split("<!-- @@@", 1)[0]
            text = Text()
            text.feed(body)
            clean = re.sub(r"\n\s*\n\s*\n+", "\n\n", "".join(text.parts)).strip()
            notices.append(f"{'-' * 78}\n{clean}")
    guard.init([ROOT / "lapse"])
    guard.write_text(TARGET, "\n\n".join(notices) + "\n")
    print(TARGET, TARGET.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
