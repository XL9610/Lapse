"""Test markers from spec/00-overview.md §3.2 and the .env.local loader from spec/92 §1."""

import os
from pathlib import Path

os.environ["LAPSE_LANG"] = "zh"  # before the first lapse import: tests run in Chinese by default
if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
    # Without a real window Chromium loses its graphics context all the time, and under load the
    # process then ends (0x80000003). On a desktop this does not happen.
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

import pytest  # noqa: E402

from lapse import guard, i18n  # noqa: E402
from lapse.env import load_env_local  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
FOOTAGE_VARS = (
    "LAPSE_FOOTAGE_FUJI_SUNSET",
    "LAPSE_FOOTAGE_SKYTREE_SUNRISE",
    "LAPSE_FOOTAGE_FUJI_MOONSET",
)


load_env_local()


def pytest_addoption(parser):
    parser.addoption("--gui", action="store_true", help="run tests marked gui")


def pytest_collection_modifyitems(config, items):
    reasons = {
        "footage": None
        if all(os.environ.get(v) for v in FOOTAGE_VARS)
        else "footage folders not configured (.env.local)",
        "lightcraft": None
        if os.environ.get("LAPSE_LIGHTCRAFT_CLI")
        else "LAPSE_LIGHTCRAFT_CLI not configured",
        "gui": None if config.getoption("--gui") else "gui tests need --gui",
    }
    for item in items:
        for marker, reason in reasons.items():
            if reason and marker in item.keywords:
                item.add_marker(pytest.mark.skip(reason=reason))


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


def init_guard_for(node) -> bool:
    """Init the guard with the footage folders for a `lightcraft` test; True if it did."""
    if node.get_closest_marker("lightcraft") is None:
        return False
    folders = [os.environ[v] for v in FOOTAGE_VARS if os.environ.get(v)]
    if not folders:
        return False
    guard.init(folders)
    return True


@pytest.fixture(autouse=True)
def _lightcraft_guard(request):
    """Real LightCraft tests write through the guard, which refuses until it is initialised."""
    initialised = init_guard_for(request.node)
    yield
    if initialised:
        guard.reset()


@pytest.fixture(autouse=True)
def _temp_home(tmp_path_factory, monkeypatch):
    """The home folder is a per-test temp folder, for the test and every child process it starts."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))


@pytest.fixture(autouse=True)
def _temp_recent_file(tmp_path_factory, monkeypatch):
    """The recent list is a per-test temp file, never the user's `~/.lapse/recent.json`."""
    from lapse import recent

    file = tmp_path_factory.mktemp("recent_home") / "recent.json"
    monkeypatch.setattr(recent, "default_file", lambda: file)


@pytest.fixture(autouse=True)
def _temp_export_file(tmp_path_factory, monkeypatch):
    """The last export folder is a per-test temp file, never the user's `~/.lapse/export.json`."""
    from lapse import export

    file = tmp_path_factory.mktemp("export_home") / "export.json"
    monkeypatch.setattr(export, "default_export_file", lambda: file)


@pytest.fixture(autouse=True)
def _no_log_files(monkeypatch):
    """A test that calls `main` in this process does not leave the log files switched on for the
    next one; a child process writes them, into its temp home."""
    from lapse import diagnostics

    monkeypatch.setattr(diagnostics, "start", lambda command: None)


@pytest.fixture(autouse=True)
def _empty_photos_root(tmp_path_factory, monkeypatch):
    """The folder screen's root is an empty tmp folder, never the machine's Pictures folder."""
    monkeypatch.setenv("LAPSE_PHOTOS_DIR", str(tmp_path_factory.mktemp("photos_root")))


@pytest.fixture(autouse=True)
def _language(tmp_path_factory, monkeypatch):
    """Every test starts in `zh` with strict text lookup and a temp settings file, never the real
    `~/.lapse/settings.json`; the fixture `english` switches one test to `en`."""
    file = tmp_path_factory.mktemp("settings_home") / "settings.json"
    monkeypatch.setattr(i18n, "settings_file", lambda: file)
    i18n.reset()
    i18n.set_strict(True)
    yield
    i18n.reset()


@pytest.fixture
def english():
    """Run the test in English (the autouse fixture resets the language afterwards)."""
    i18n.set_language("en")


@pytest.fixture(autouse=True)
def _mcp_children_inherit_language(monkeypatch):
    """The MCP client starts a server with a cleaned environment: let `LAPSE_LANG` through."""
    from mcp.client import stdio

    monkeypatch.setattr(
        stdio, "DEFAULT_INHERITED_ENV_VARS", [*stdio.DEFAULT_INHERITED_ENV_VARS, "LAPSE_LANG"]
    )
