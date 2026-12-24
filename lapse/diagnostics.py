"""Log files and the diagnostics package (spec/19-diagnostics.md). No Qt.

`start` is called once by the window, `lapse run` and `lapse mcp`: from then on what `lapse` logs
goes to `~/.lapse/logs/`, written through `lapse.guard`. `log_step` logs the start, the end and the
duration of a step. `package` reads the logs and gives the files of the package, with the user name
taken out of all of them (the one place that does it); `save_package` writes them as a zip.
"""

import atexit
import getpass
import io
import logging
import platform
import re
import sys
import threading
import time
import zipfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from string import ascii_lowercase, digits

from lapse import __version__, guard, i18n
from lapse.export import FfmpegNotFoundError, find_ffmpeg
from lapse.lightcraft import check_version, lightcraft_config
from lapse.project import is_photo_folder

FILE_BYTES = 1_000_000  # a log file this big is followed by a new one
FILES = 5
VERSION_SECONDS = 10  # how long LightCraft may take to answer `--version`

_log = logging.getLogger(__name__)

type Files = Sequence[tuple[str, bytes]]


def logs_dir() -> Path:
    """The per-user folder, resolved at call time (tests point the home folder at a temp one)."""
    return Path.home() / ".lapse" / "logs"


def _log_files() -> list[Path]:
    """The log files, oldest first (their names hold their start time)."""
    return sorted(logs_dir().glob("lapse-*.log"))


class LogFiles(logging.Handler):
    """Writes each record through the guard, at the end of the newest log file. Several processes
    may write to the same one. A failure is dropped: logging never disturbs the work (DIAG-R1)."""

    _file: Path | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record) + "\n"
            guard.append_text(self._current(), text)
        except Exception:
            self._file = None  # look for the file again: the folder may have been deleted

    def _current(self) -> Path:
        if self._file is None:
            guard.make_dir(logs_dir(), parents=True, exist_ok=True)
            self._file = next(reversed(_log_files()), None)
        if self._file is None or (self._file.exists() and self._file.stat().st_size >= FILE_BYTES):
            self._file = logs_dir() / time.strftime("lapse-%Y%m%d-%H%M%S.log")
            for old in _log_files()[: -(FILES - 1)]:
                guard.delete(old)
        return self._file


def _ours(record: logging.LogRecord) -> bool:
    return record.name.startswith("lapse") or record.levelno >= logging.WARNING


def start(command: Sequence[str]) -> None:
    """Log this process from now on; ``command`` is its arguments. Never raises."""
    handler = LogFiles()
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(process)d] %(levelname)s %(name)s: %(message)s")
    )
    handler.addFilter(_ours)
    for name in ("lapse", "mcp", "asyncio"):
        logging.getLogger(name).addHandler(handler)
    ours = logging.getLogger("lapse")
    ours.setLevel(logging.INFO)
    ours.propagate = False  # the `mcp` library prints what reaches the root logger
    _log_uncaught()
    _log.info("started: %s", list(command))
    atexit.register(_log.info, "ended")
    # On its own thread, because LightCraft is asked for its version. Not a daemon: the exit waits
    # for it, at most VERSION_SECONDS.
    threading.Thread(target=lambda: _log.info("%s", about())).start()


def _log_uncaught() -> None:
    """Log what nothing caught, then report it as before."""
    main, thread = sys.excepthook, threading.excepthook

    def on_main(kind, error, trace) -> None:
        _log.critical("not caught", exc_info=(kind, error, trace))
        main(kind, error, trace)

    def on_thread(args) -> None:
        _log.critical(
            "not caught, in a thread", exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
        )
        thread(args)

    sys.excepthook, threading.excepthook = on_main, on_thread


@contextmanager
def log_step(what: str, cancelled: Callable[[], bool]) -> Iterator[None]:
    """Log the start and the end of the step ``what`` with how long it took (DIAG-R2)."""
    began = time.monotonic()
    _log.info("%s: start", what)
    try:
        yield
    except Exception as error:
        took = time.monotonic() - began
        if cancelled():
            _log.info("%s: cancelled after %.1f s", what, took)
        else:
            _log.error("%s: failed after %.1f s: %s: %s", what, took, type(error).__name__, error)
        raise
    asked = " (a cancel was asked for)" if cancelled() else ""
    _log.info("%s: done after %.1f s%s", what, time.monotonic() - began, asked)


def _system() -> str:
    # not `platform.platform()` on Windows: it asks WMI, which can take seconds, and an exit
    # in the middle of the question crashes Python 3.12
    if guard.WINDOWS:
        version = sys.getwindowsversion()
        return f"Windows {version.major}.{version.minor}.{version.build}"
    return platform.platform()


@cache
def about() -> str:
    """The versions and program paths, read once per process."""
    config = lightcraft_config()
    limit = time.monotonic() + VERSION_SECONDS

    def runner(args, **kwargs):
        return guard.run(args, cancelled=lambda: time.monotonic() > limit, **kwargs)

    try:
        folder = guard.make_dir(logs_dir(), parents=True, exist_ok=True)
        check = check_version(folder, runner=runner)
        lightcraft = check.version or check.message
    except (OSError, guard.RunCancelled) as error:
        lightcraft = f"no version: {error}"
    try:
        ffmpeg = str(find_ffmpeg())
    except FfmpegNotFoundError as error:
        ffmpeg = str(error)
    return "\n".join(
        (
            f"Lapse {__version__}, language {i18n.language()}",
            f"Python {platform.python_version()}: {sys.executable}",
            f"System: {_system()}",
            f"LightCraft {lightcraft}",
            f"LightCraft programs: {config.cli} {config.app}",
            f"FFmpeg: {ffmpeg}",
        )
    )


# where a user name in Latin letters or digits may begin and end, so that `ann` stays inside
# `annapurna`: not between two small letters, two capitals or two digits
_END = "".join(f"(?-i:(?<![{kind}])|(?![{kind}]))" for kind in ("a-z", "A-Z", "0-9"))
# it may also begin right after an escaped character, whose last sign looks like one of them
_BEGIN = rf"(?:{_END}|(?<=%[0-9a-f]{{2}})|(?<=\\x[0-9a-f]{{2}})|(?<=\\u[0-9a-f]{{4}})|(?<=\\[ntr]))"


def _written(char: str) -> str:
    r"""A pattern for one character of the user name in every way a log can hold it: itself, JSON's
    `\uXXXX`, Python's `\xXX` and a URL's `%XX`, with any number of backslashes. Small and capital:
    IGNORECASE does not see that two escapes are the same letter."""
    if len(char.upper()) == 1 and char.upper() != char and not char.isascii():
        return f"(?:{_one_case(char)}|{_one_case(char.upper())})"
    return f"(?:{_one_case(char)})"


def _one_case(char: str) -> str:
    data = char.encode("utf-8", "surrogatepass")
    units = char.encode("utf-16-be", "surrogatepass").hex()
    ways = (
        r"\\*'" if char == "'" else re.escape(char),
        "".join(rf"\\+u{units[i : i + 4]}" for i in range(0, len(units), 4)),
        rf"\\+x{ord(char):02x}",
        "".join(rf"\\+x{byte:02x}" for byte in data),
        "".join(f"%{byte:02x}" for byte in data),
    )
    return "|".join(ways)


def _named(name: str) -> str:
    """A pattern for the user name ``name``, wherever it stands in a path."""
    begin, end = (char in ascii_lowercase + digits for char in (name[0], name[-1]))
    return (_BEGIN if begin else "") + "".join(map(_written, name)) + (_END if end else "")


def _user_patterns() -> list[re.Pattern[str]]:
    """What stands for the user in a log: the name of the home folder and of the account, then any
    folder right under `Users` (a short name such as `ANNLEE~1`, another account). Group 1, when
    there is one, stays.

    ponytail: a user name that is an everyday word (`step`, `1`) hides that word everywhere; match
    it as a whole folder name only if a log ever gets unreadable by it.
    """
    names = {Path.home().name.lower()}
    try:
        names.add(getpass.getuser().lower())
    except (OSError, KeyError, ImportError):
        pass
    # a name that holds the other one goes first
    found = [_named(name) for name in sorted(names, key=len, reverse=True) if name]
    found.append(r"([\\/]Users[\\/]+)[^\\/\r\n\"'<>|:*?]+")
    return [re.compile(pattern, re.IGNORECASE) for pattern in found]


_IMAGE = re.compile(r"data:[\w.+/-]*(?:;[\w=-]+)*,[\w+/=%-]*")
_PLACE = re.compile(r"^.*(?:gps|latitude|longitude).*$", re.IGNORECASE | re.MULTILINE)


def without_images(text: str) -> str:
    """``text`` without the content of `data:` URLs (the page gets its pictures that way)."""
    return _IMAGE.sub("data:(removed)", text)


def _private(text: str, users: Sequence[re.Pattern[str]]) -> str:
    """``text`` as it may leave the computer (DIAG-R3)."""
    text = without_images(text)
    for user in users:
        text = user.sub(r"\1<user>" if user.groups else "<user>", text)
    return _PLACE.sub(lambda line: re.sub(r"\d", "#", line.group()), text)


def package() -> Files:
    """The files of the diagnostics package, name and content, ready to save."""
    texts = [("about.txt", about() + "\n")]
    for file in _log_files():
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            text = f"not readable: {error}\n"
        texts.append((file.name, text))
    users = _user_patterns()
    return [(name, _private(text, users).encode()) for name, text in texts]


def save_package(target: guard.PathArg, files: Files) -> Path:
    """Write ``files`` as the zip ``target``. Raises `guard.FootageWriteError` for a place inside a
    photo folder and `OSError` when it cannot be written; both leave nothing behind (DIAG-R4)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files:
            archive.writestr(name, content)
    photos = [folder for folder in Path(target).resolve().parents if is_photo_folder(folder)]
    return guard.save_chosen(target, buffer.getvalue(), photos)
