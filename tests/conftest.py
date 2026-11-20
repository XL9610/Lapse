"""Test markers from spec/00-overview.md §3.2 and the .env.local loader from spec/92 §1."""

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
FOOTAGE_VARS = (
    "LAPSE_FOOTAGE_FUJI_SUNSET",
    "LAPSE_FOOTAGE_SKYTREE_SUNRISE",
    "LAPSE_FOOTAGE_FUJI_MOONSET",
)


def _load_env_local() -> None:
    # ponytail: test-only copy of the loader; the app gets its own when spec 92 §1 is built.
    path = ROOT / ".env.local"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


_load_env_local()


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
