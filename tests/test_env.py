"""The `.env.local` loader (spec 92 §1): file values load, the system environment wins."""

import os
import sys

from lapse import env
from lapse.env import load_env_local


def _env_file(tmp_path, text):
    path = tmp_path / ".env.local"
    path.write_text(text, encoding="utf-8")
    return path


def test_file_values_are_loaded(tmp_path, monkeypatch):
    monkeypatch.delenv("LAPSE_TEST_ONLY_IN_FILE", raising=False)
    load_env_local(_env_file(tmp_path, "LAPSE_TEST_ONLY_IN_FILE=from file\n"))
    assert os.environ["LAPSE_TEST_ONLY_IN_FILE"] == "from file"


def test_existing_variable_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_TEST_SET", "system")
    load_env_local(_env_file(tmp_path, "LAPSE_TEST_SET=file\n"))
    assert os.environ["LAPSE_TEST_SET"] == "system"


def test_existing_empty_variable_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_TEST_EMPTY", "")
    load_env_local(_env_file(tmp_path, "LAPSE_TEST_EMPTY=file\n"))
    assert os.environ["LAPSE_TEST_EMPTY"] == ""


def test_comments_blank_lines_and_lines_without_equals_are_skipped(tmp_path, monkeypatch):
    for name in ("LAPSE_TEST_COMMENTED", "#LAPSE_TEST_COMMENTED", "LAPSE_TEST_NO_EQUALS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("LAPSE_TEST_KEPT", raising=False)
    before = dict(os.environ)
    load_env_local(
        _env_file(
            tmp_path,
            "\n   \n# LAPSE_TEST_COMMENTED=1\n  #LAPSE_TEST_COMMENTED=2\n"
            "LAPSE_TEST_NO_EQUALS\nLAPSE_TEST_KEPT=yes\n",
        )
    )
    monkeypatch.delenv("LAPSE_TEST_KEPT")
    assert dict(os.environ) == before


def test_whitespace_is_stripped(tmp_path, monkeypatch):
    monkeypatch.delenv("LAPSE_TEST_SPACED", raising=False)
    load_env_local(_env_file(tmp_path, "  LAPSE_TEST_SPACED  =  a value = with equals  \n"))
    assert os.environ["LAPSE_TEST_SPACED"] == "a value = with equals"


def test_missing_file_is_fine(tmp_path):
    before = dict(os.environ)
    load_env_local(tmp_path / "does-not-exist" / ".env.local")
    assert dict(os.environ) == before


def test_an_installed_copy_reads_no_env_local(tmp_path, monkeypatch):
    """INS-AC2: from source the default file loads, in the frozen program it does not."""
    monkeypatch.setattr(env, "ENV_LOCAL", _env_file(tmp_path, "LAPSE_TEST_DEFAULT=yes\n"))
    monkeypatch.setenv("LAPSE_TEST_DEFAULT", "")
    monkeypatch.delenv("LAPSE_TEST_DEFAULT")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    load_env_local()
    assert "LAPSE_TEST_DEFAULT" not in os.environ
    monkeypatch.delattr(sys, "frozen")
    load_env_local()
    assert os.environ["LAPSE_TEST_DEFAULT"] == "yes"
