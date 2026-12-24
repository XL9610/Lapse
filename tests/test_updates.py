"""UI-R27, UI-AC29: is there a newer Lapse. No test reaches GitHub: the answers are fakes, or come
from a server of the test on this computer."""

import ast
import http.server
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from lapse import i18n, settings, updates
from lapse.lightcraft import lightcraft_config
from lapse.ui_session import Session, browse_only_notice
from tests.test_load_folder import Rig, make_folder

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def github(monkeypatch):
    """What GitHub answers (bytes, or an error to raise) and how often it was asked."""

    class Fake:
        answer: bytes | Exception = b'{"tag_name": "v0.10.0"}'
        asked = 0

        def __call__(self):
            self.asked += 1
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

    fake = Fake()
    monkeypatch.setattr(updates, "fetch", fake)
    monkeypatch.setattr(updates, "__version__", "0.9.1")
    return fake


def notice(session: Session) -> dict | None:
    return session.state(lightcraft_config())["notice"]


@pytest.mark.parametrize(
    ("tag", "newer"),
    [
        ("v0.10.0", "0.10.0"),  # as numbers: as text it is older than 0.9.1
        ("v0.9.2", "0.9.2"),
        ("v1.0.0", "1.0.0"),
        ("v0.9.1", None),
        ("v0.9.0", None),
        ("v0.8.99", None),
    ],
)
def test_versions_are_compared_as_numbers(github, tag, newer):
    github.answer = json.dumps({"tag_name": tag}).encode()
    assert updates.newer_version() == newer


@pytest.mark.parametrize(
    "answer",
    [
        URLError("no network"),
        TimeoutError("timed out"),
        HTTPError(updates.LATEST, 404, "Not Found", None, None),  # no release yet
        HTTPError(updates.LATEST, 403, "rate limit exceeded", None, None),
        b"",
        b"<html>sign in to this Wi-Fi</html>",
        b"\xff\xfe",
        b"[]",
        b"[" * 100_000,
        b'{"message": "hello"}',
        *(
            json.dumps({"tag_name": tag}).encode()
            for tag in (None, 9, "", "9.9.9", "v9.9", "v9.9.9-beta1", "v9.9.9\n", "v٩.٩.٩")
        ),
        b'{"tag_name": "v%s.0.0"}' % (b"9" * 5000),
    ],
    ids=lambda answer: repr(answer)[:30],
)
def test_no_answer_and_a_strange_one_are_one_line_in_the_log(github, answer, caplog):
    github.answer = answer
    caplog.set_level("INFO", "lapse")
    session = Session()
    session.check_update()
    assert notice(session) is None
    assert len(caplog.records) == 1 and "\n" not in caplog.text.strip()
    assert caplog.records[0].levelname == "INFO" and len(caplog.text) < 400


def test_the_notice_has_a_key_and_stays_until_it_is_closed(github, tmp_path):
    session = Session()
    session.check_update()
    shown = notice(session)
    assert shown["title"] == "有新版本 0.10.0"
    assert shown["action"] == {"label": "打开下载页", "key": "open_releases"} and shown["quiet"]
    session.notice = browse_only_notice()  # any other notice goes first
    assert notice(session) == browse_only_notice()
    session.dismiss()
    assert notice(session) == shown
    session.dismiss()
    assert notice(session) is None and github.asked == 1


def test_switched_off_nobody_is_asked(github, monkeypatch):
    monkeypatch.setattr(i18n, "settings_file", lambda: Path.home() / ".lapse" / "settings.json")
    monkeypatch.setattr(settings, "look", lambda picked=None: settings.Programs())
    session = Session()
    session.check_update()
    session.open_settings()

    def chosen() -> list[str]:
        page = session.state(lightcraft_config())["settings"]
        return [option["value"] for option in page["updates"]["options"] if option["selected"]]

    assert chosen() == ["on"]
    session.set_update_check("off")
    assert chosen() == ["off"] and notice(session) is None
    assert i18n.read_settings() == {"check_updates": False}
    Session().check_update()  # the next start
    assert github.asked == 1
    session.set_update_check("anything else")
    assert chosen() == ["off"]
    session.set_update_check("on")
    assert chosen() == ["on"] and i18n.read_settings() == {}


def test_the_start_does_not_wait_and_a_folder_loads_meanwhile(monkeypatch, tmp_path):
    answer = threading.Event()

    def slow() -> bytes:
        answer.wait(20)
        return b'{"tag_name": "v99.0.0"}'

    monkeypatch.setattr(updates, "fetch", slow)
    rig = Rig(tmp_path)
    try:
        started = time.monotonic()
        rig.session.check_update()
        assert time.monotonic() - started < 1
        assert rig.session.load_folder(make_folder(tmp_path, "a", 3))
        rig.settle()
        assert notice(rig.session) is None
        answer.set()
        rig.drain_until(lambda: rig.session.update is not None)
        assert notice(rig.session)["title"] == "有新版本 99.0.0"
    finally:
        answer.set()
        rig.release.set()
        rig.session.close()
        rig.scheduler.shutdown()


@pytest.fixture
def server(monkeypatch):
    """A web server on this computer in the place of GitHub: `seen` is what it was sent, `wait` how
    long it takes to answer."""
    seen: list[tuple[str, dict[str, str]]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        wait = 0.0

        def do_GET(self):
            seen.append((self.command + " " + self.path, dict(self.headers)))
            time.sleep(Handler.wait)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"tag_name": "v99.0.0"}')

        def log_message(self, *args):
            pass

    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    web.handle_error = lambda *args: None  # the client has gone away
    threading.Thread(target=web.serve_forever, daemon=True).start()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(updates, "LATEST", f"http://127.0.0.1:{web.server_port}/latest")
    yield Handler, seen
    web.shutdown()
    web.server_close()


def test_the_question_says_nothing_about_the_user(server):
    _, seen = server
    assert updates.newer_version() == "99.0.0"
    [(line, headers)] = seen
    assert line == "GET /latest"
    assert headers.pop("Host").startswith("127.0.0.1")
    assert headers == {
        "User-Agent": "Lapse",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }


def test_a_server_that_does_not_answer_is_given_up(server, monkeypatch):
    handler, _ = server
    handler.wait = 3
    assert updates.TIMEOUT <= 5
    monkeypatch.setattr(updates, "TIMEOUT", 0.2)
    started = time.monotonic()
    assert updates.newer_version() is None
    assert time.monotonic() - started < 2


def test_the_addresses_are_fixed():
    assert updates.LATEST == "https://api.github.com/repos/XL9610/Lapse/releases/latest"
    assert updates.RELEASES == "https://github.com/XL9610/Lapse/releases"


def test_only_the_start_of_the_window_asks():
    """`run_ui` is the one caller, after the folder of the command line and the settings page."""
    callers = []
    for path in sorted((ROOT / "lapse").rglob("*.py")):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(function, ast.FunctionDef):
                called = [
                    node.func.attr
                    for node in ast.walk(function)
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                ]
                callers += [(path.name, function.name)] * called.count("check_update")
    assert callers == [("app.py", "run_ui")]


# the commands run in a child whose process ends with code 77 at the first look at the network;
# an address on this computer is the socket pair the event loop of the MCP server wakes up with
NO_NETWORK = """
import os, sys
def watch(event, args):
    if event == "socket.getaddrinfo" or (
        event in ("socket.connect", "socket.sendto") and args[1][0] != "127.0.0.1"
    ):
        os.write(2, f"network: {event} {args}".encode())
        os._exit(77)
sys.addaudithook(watch)
from lapse.__main__ import main
for command in sys.argv[1].split("|"):
    try:
        print(command, main([part.replace("FOLDER", sys.argv[2]) for part in command.split()]))
    except SystemExit as end:
        print(command, end.code)
"""


@pytest.mark.parametrize(
    "commands",
    ["--version|status FOLDER|run FOLDER -o FOLDER.mp4 --to 1|repair FOLDER|status FOLDER", "mcp"],
)
def test_the_command_line_and_mcp_open_no_connection(commands, tmp_path):
    folder = make_folder(tmp_path, "a", 2)
    done = subprocess.run(
        [sys.executable, "-c", NO_NETWORK, commands, str(folder)],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1].endswith(" 0")  # the last command did its work
