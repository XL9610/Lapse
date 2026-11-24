"""The autouse guard fixture of conftest.py touches `lightcraft` tests only."""

import pytest

from lapse import guard
from tests.conftest import FOOTAGE_VARS, init_guard_for


class Node:
    def __init__(self, *markers):
        self.markers = markers

    def get_closest_marker(self, name):
        return name if name in self.markers else None


@pytest.fixture
def footage(monkeypatch, tmp_path):
    for i, var in enumerate(FOOTAGE_VARS):
        monkeypatch.setenv(var, str(tmp_path / f"f{i}"))
    return [tmp_path / f"f{i}" for i in range(len(FOOTAGE_VARS))]


def test_unmarked_test_is_left_alone(footage):
    assert guard._footage_dirs is None  # the autouse fixture did nothing for this test
    assert init_guard_for(Node()) is False
    assert init_guard_for(Node("footage")) is False
    assert guard._footage_dirs is None


def test_lightcraft_test_gets_every_footage_folder(footage):
    try:
        assert init_guard_for(Node("lightcraft", "footage")) is True
        assert guard._footage_dirs == tuple(footage)
        with pytest.raises(guard.FootageWriteError):
            guard.write_text(footage[1] / "x.txt", "x")
    finally:
        guard.reset()


def test_no_footage_configured_leaves_guard_uninitialised(monkeypatch):
    for var in FOOTAGE_VARS:
        monkeypatch.delenv(var, raising=False)
    assert init_guard_for(Node("lightcraft")) is False
    assert guard._footage_dirs is None
