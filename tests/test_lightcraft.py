"""LightCraft config and version check: LC-AC3 (spec 12 LC-R1, LC-R2), without LightCraft."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from lapse import guard, lightcraft
from lapse.lightcraft import EXPECTED_VERSION, check_version, compare_versions, lightcraft_config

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
    assert (result.state, result.version, result.message) == ("ok", "0.23.0", "")
    assert len(runner.calls) == 1
    args, kwargs = runner.calls[0]
    assert isinstance(args, list)
    assert [str(a) for a in args] == [str(Path(CLI)), "--version"]
    assert list(kwargs.pop("outputs")) == []
    assert kwargs == {"cwd": tmp_path}


@pytest.mark.parametrize("version", ["0.23.0", "0.23.0-rc.1"])
def test_the_expected_version_is_ok(configured, tmp_path, version):
    """LC-AC3 case 1: `0.23.0` is fine; a suffix is not compared."""
    result = check_version(tmp_path, runner=Runner(stdout=f"lightcraft-cli {version}\n".encode()))
    assert (result.state, result.version, result.message) == ("ok", version, "")


@pytest.mark.parametrize("version", ["0.24.0", "0.23.1", "0.24.0-beta.1", "0.23.10", "1.0"])
def test_a_newer_version_warns_and_goes_on(configured, tmp_path, version):
    """LC-AC3 case 2: a newer version gives the LC-R1 warning, and the run may carry on."""
    result = check_version(tmp_path, runner=Runner(stdout=f"lightcraft-cli {version}\n".encode()))
    assert (result.state, result.version) == ("warning", version)
    assert result.message == (
        f"检测到 LightCraft {version}。Lapse 只在 0.23.0 上验证过，新版本的结果可能不同。"
    )


@pytest.mark.parametrize("version", ["0.21.1", "0.22.9", "0.9.0", "0.23"])
def test_an_older_version_is_unsupported(configured, tmp_path, version):
    """LC-AC3 case 3: an older version is "unsupported": the message names it and says upgrade."""
    result = check_version(tmp_path, runner=Runner(stdout=f"lightcraft-cli {version}\n".encode()))
    expected = "unsupported" if version != "0.23" else "ok"  # 0.23 is 0.23.0 numerically
    assert result.state == expected
    if expected == "unsupported":
        assert result.version == version
        assert result.message == (
            f"检测到 LightCraft {version}。Lapse 需要 0.23.0 或更新的版本，请升级 LightCraft。"
        )


@pytest.mark.parametrize(
    ("version", "other", "order"),
    [
        ("0.23.0", "0.21.1", 1),
        ("0.23.10", "0.23.9", 1),
        ("0.9.0", "0.23.0", -1),
        ("0.23", "0.23.0", 0),
        ("0.24.0-beta.1", "0.24.0", 0),
        ("0.23.1-rc", "0.23.0", 1),
    ],
)
def test_versions_compare_as_numbers_segment_by_segment(version, other, order):
    assert compare_versions(version, other) == order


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


@pytest.mark.parametrize("version", ["0.23.0/../x", "0.23.0:1", "0.23.0;x", "0.23.0\\x"])
def test_a_version_with_other_characters_is_unreadable(configured, tmp_path, version):
    """LC-R1: only letters, digits, dots, plus and minus (the version names a folder)."""
    result = check_version(tmp_path, runner=Runner(stdout=f"lightcraft-cli {version}\n".encode()))
    assert (result.state, result.version) == ("warning", None)


def test_the_download_page_is_the_release_of_the_supported_version():
    """The settings page's download key opens the page of the version Lapse supports, which is
    also the one the README names."""
    assert lightcraft.DOWNLOAD_PAGE.endswith(f"/releases/tag/v{lightcraft.EXPECTED_VERSION}")
    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    assert lightcraft.DOWNLOAD_PAGE in readme
    for name in ("README.md", "README.zh.md"):
        text = (Path(__file__).parent.parent / name).read_text(encoding="utf-8")
        assert "0.21" not in text  # one LightCraft version everywhere
