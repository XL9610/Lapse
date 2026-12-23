"""Is there a newer Lapse? (UI-R27) The only module that uses the network, and only the window
calls it (`lapse.ui_session.Session.check_update`): one GET of `LATEST`, once per start.

GitHub answers with the newest published release; drafts and prereleases are never in that answer.
The user can switch the question off on the settings page (`check_updates` in
`~/.lapse/settings.json`; only `false` is off). Nothing is downloaded: the notice opens `RELEASES`
in the browser.
"""

import json
import logging
import re

from lapse import __version__
from lapse.i18n import read_settings

LATEST = "https://api.github.com/repos/XL9610/Lapse/releases/latest"
RELEASES = "https://github.com/XL9610/Lapse/releases"
TIMEOUT = 5.0  # seconds
TAG = re.compile(r"v(\d{1,5})\.(\d{1,5})\.(\d{1,5})", re.ASCII)  # INS-R12: "v" and the version

_log = logging.getLogger(__name__)


def enabled() -> bool:
    return read_settings().get("check_updates") is not False


def fetch() -> bytes:
    """GitHub's answer. The headers say `Lapse` and nothing else: no version, system or id."""
    from urllib.request import Request, urlopen  # not loaded unless the question is asked

    with urlopen(Request(LATEST, headers={"User-Agent": "Lapse"}), timeout=TIMEOUT) as reply:
        return reply.read(1_000_000)


def newer_version() -> str | None:
    """The newest published version when it is newer than this one, else None. It never raises: no
    network, no release yet (404), a rate limit or a strange answer is one line in the log."""
    try:
        tag = json.loads(fetch())["tag_name"]
        newest = tuple(int(part) for part in TAG.fullmatch(tag).groups())
    except Exception as error:
        _log.info("update check: no answer (%s: %.200s)", type(error).__name__, error)
        return None
    _log.info("update check: the newest release is %s", tag)
    here = tuple(int(part) for part in __version__.split("."))
    return tag.removeprefix("v") if newest > here else None
