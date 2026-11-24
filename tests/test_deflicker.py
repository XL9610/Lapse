"""Deflicker LUT storage in the project's deflicker/ folder, through the guard (PRJ-R5)."""

import numpy as np
import pytest

from lapse import guard
from lapse.deflicker import load_lut, save_lut


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def footage(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    return footage


@pytest.fixture
def project(tmp_path, footage):
    """A project folder, with the guard initialised against a footage folder next to it."""
    project = tmp_path / "project"
    project.mkdir()
    guard.init([footage])
    return project


def _lut():
    return np.stack([np.linspace(0, 255, 256) + c for c in range(3)])


def test_save_and_load_round_trip(project):
    folder = project / "deflicker"
    path = save_lut(folder, 12, _lut())
    assert path == (folder / "000012.npy").resolve()
    assert (folder / "000012.npy").is_file()
    lut = load_lut(folder, 12)
    assert lut.dtype == np.float32
    assert lut.shape == (3, 256)
    assert np.array_equal(lut, _lut().astype(np.float32))


def test_load_rejects_wrong_shape(project):
    folder = project / "deflicker"
    folder.mkdir()
    np.save(folder / "000003.npy", np.zeros((2, 256), np.float32))
    with pytest.raises(ValueError):
        load_lut(folder, 3)


def test_save_refused_before_guard_init(tmp_path):
    folder = tmp_path / "project" / "deflicker"
    with pytest.raises(guard.GuardNotInitialisedError):
        save_lut(folder, 12, _lut())
    assert not (tmp_path / "project").exists()


def test_save_refused_inside_footage(project, footage):
    folder = footage / "deflicker"
    with pytest.raises(guard.FootageWriteError):
        save_lut(folder, 12, _lut())
    assert list(footage.iterdir()) == []
