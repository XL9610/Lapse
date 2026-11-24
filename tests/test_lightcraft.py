"""LightCraft config and version check: LC-AC3 (spec 12 LC-R1, LC-R2), without LightCraft."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from lapse import guard
from lapse.lightcraft import EXPECTED_VERSION, check_version, lightcraft_config

CLI = "/opt/lightcraft/lightcraft-cli"
APP = "/opt/lightcraft/lightcraft"


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def project(tmp_path):
    """A project folder, with the guard initialised against a footage folder next to it."""
    footage = tmp_path / "footage"
    project = tmp_path / "project"
    footage.mkdir()
    project.mkdir()
    guard.init([footage])
    return project


@pytest.fixture
def no_launch(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("a program was started")

    monkeypatch.setattr(guard.subprocess, "run", fail)
    monkeypatch.setattr(guard.subprocess, "Popen", fail)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", APP)


class Runner:
    """A stand-in for `guard.run` that records its calls and returns a set result."""

    def __init__(self, stdout=b"", returncode=0, raises=None):
        self.stdout = stdout
        self.returncode = returncode
        self.raises = raises
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, b"")


def _never_called(*args, **kwargs):
    pytest.fail("the runner was called")


def test_recorded_version_is_ok(configured, fixtures_dir, tmp_path):
    """LC-AC3: the recorded `lightcraft-cli --version` output passes the check."""
    recorded = json.loads((fixtures_dir / "lightcraft" / "version.json").read_text("utf-8"))
    runner = Runner(stdout=recorded["stdout"].encode("utf-8"))
    result = check_version(tmp_path, runner=runner)
    assert (result.state, result.version, result.message) == ("ok", "0.21.1", "")
    assert len(runner.calls) == 1
    args, kwargs = runner.calls[0]
    assert isinstance(args, list)
    assert [str(a) for a in args] == [str(Path(CLI)), "--version"]
    assert list(kwargs.pop("outputs")) == []
    assert kwargs == {"cwd": tmp_path}


def test_other_version_warns(configured, tmp_path):
    """LC-AC3: a different version gives a warning naming both versions."""
    result = check_version(tmp_path, runner=Runner(stdout=b"lightcraft-cli 0.22.0\n"))
    assert (result.state, result.version) == ("warning", "0.22.0")
    assert "0.22.0" in result.message
    assert EXPECTED_VERSION in result.message


@pytest.mark.parametrize(
    "runner",
    [
        Runner(stdout=b"something else entirely"),
        Runner(stdout=b"lightcraft-cli 0.21.1", returncode=2),
        Runner(raises=FileNotFoundError(2, "No such file or directory")),
        Runner(raises=guard.GuardNotInitialisedError("guard not initialised")),
    ],
    ids=["unparseable", "non-zero-exit", "missing-program", "guard-refused"],
)
def test_other_outcomes_warn(configured, tmp_path, runner):
    result = check_version(tmp_path, runner=runner)
    assert result.state == "warning"
    assert EXPECTED_VERSION in result.message
    assert "继续" in result.message
    assert len(runner.calls) == 1


def test_real_guard_run_end_to_end(monkeypatch, project):
    """`python --version` goes through `guard.run` and is not `lightcraft-cli …`."""
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", sys.executable)
    result = check_version(project)
    assert result.state == "warning"
    assert result.version is None


@pytest.mark.parametrize("unset", ["deleted", "empty"])
def test_not_configured(monkeypatch, no_launch, tmp_path, unset):
    """LC-AC3: unconfigured paths report 未配置 with their names; nothing is started."""
    for name in ("LAPSE_LIGHTCRAFT_CLI", "LAPSE_LIGHTCRAFT_APP"):
        if unset == "deleted":
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, "")
    config = lightcraft_config()
    assert not config.configured
    assert config.status.startswith("未配置")
    assert "LAPSE_LIGHTCRAFT_CLI" in config.status
    assert "LAPSE_LIGHTCRAFT_APP" in config.status
    assert config.missing == ("LAPSE_LIGHTCRAFT_CLI", "LAPSE_LIGHTCRAFT_APP")
    assert (config.cli, config.app) == (None, None)
    result = check_version(tmp_path, runner=_never_called)
    assert result.state == "not_configured"
    assert result.version is None
    assert result.message == config.status


@pytest.mark.parametrize(
    ("missing", "present"),
    [
        ("LAPSE_LIGHTCRAFT_CLI", "LAPSE_LIGHTCRAFT_APP"),
        ("LAPSE_LIGHTCRAFT_APP", "LAPSE_LIGHTCRAFT_CLI"),
    ],
)
def test_one_missing_names_only_that_one(monkeypatch, no_launch, missing, present):
    monkeypatch.delenv(missing, raising=False)
    monkeypatch.setenv(present, "/opt/lightcraft/x")
    config = lightcraft_config()
    assert not config.configured
    assert config.status.startswith("未配置")
    assert missing in config.status
    assert present not in config.status
    assert config.missing == (missing,)


def test_cli_missing_is_not_configured(monkeypatch, no_launch, tmp_path):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", "")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", APP)
    assert check_version(tmp_path, runner=_never_called).state == "not_configured"


def test_configured(configured):
    config = lightcraft_config()
    assert config.configured
    assert config.missing == ()
    assert (config.cli, config.app) == (Path(CLI), Path(APP))
    assert config.status == "已配置"


def test_config_never_raises(monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", ':|<>*?\\ 中文"')
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", " ")
    assert lightcraft_config().configured
