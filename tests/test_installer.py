"""The checks of the installer build (spec 20): INS-AC3, and that the repo has what it packs."""

import ctypes
import importlib.util
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
NOTICES = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def build():
    spec = importlib.util.spec_from_file_location("build_i", ROOT / "tools" / "build_installer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def program(build, tmp_path):
    """A program folder with one small file for every text the notices ask for."""
    for pattern in build.required_texts(NOTICES):
        file = tmp_path / pattern.replace("**/*", "part/LICENSE.txt")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("text", encoding="utf-8")
    return tmp_path


def test_a_complete_program_folder_passes(build, program):
    assert build.missing_texts(program, NOTICES) == []


def test_each_missing_or_empty_text_is_named(build, program):
    required = build.required_texts(NOTICES)
    assert "licenses/python-packages/pyside6/**/*" in required
    assert "_internal/lapse/web/vendor/LICENSE-react.txt" in required
    assert not [p for p in required if "jsfetch" in p]  # never installed on Windows
    required.remove("licenses/python-packages/rawpy/**/*")  # LICENSE.LibRaw is in it too
    for number, pattern in enumerate(required):
        file = next(path for path in program.glob(pattern) if path.is_file())
        if number % 2:
            file.unlink()
        else:
            file.write_bytes(b"")
        assert build.missing_texts(program, NOTICES) == [pattern]
        file.write_text("text", encoding="utf-8")


def test_a_packed_package_without_a_row_in_the_notices_is_found(build):
    assert build.unlisted_packages({"numpy", "PIL", "json", "lapse"}, NOTICES) == set()
    assert build.unlisted_packages({"numpy", "pytest"}, NOTICES) == {"pytest"}


def test_a_file_packed_from_another_program_is_found(build, tmp_path):
    packed = [
        ("a.dll", str(tmp_path / "venv" / "Lib" / "a.dll"), "BINARY"),
        ("ssl.dll", str(tmp_path / "Git" / "ssl.dll"), "BINARY"),
        ("b.dll", str(tmp_path / "venv" / ".." / "venv2" / "b.dll"), "BINARY"),
    ]
    assert build.from_elsewhere(packed, (tmp_path / "venv",)) == [packed[1][1], packed[2][1]]


def test_a_packed_qt_module_that_is_gpl_only_is_found(build):
    names = [
        r"PySide6\Qt6Core.dll",
        r"PySide6\Qt6Quick.dll",
        r"PySide6\Qt6WebEngineCore.dll",
        r"PySide6\Qt6VirtualKeyboard.dll",
        r"PySide6\plugins\platforminputcontexts\qtvirtualkeyboardplugin.dll",
        r"PySide6\QtCharts.pyd",
        r"lapse\web\charts.js",
    ]
    packed = [(name, "", "BINARY") for name in names]
    assert build.gpl_only_qt(packed) == names[3:6]


def test_setup_cannot_be_cancelled_once_the_old_version_is_gone():
    """INS-R7: the first thing setup does is delete the old libraries."""
    script = (ROOT / "tools" / "installer" / "lapse.iss").read_text(encoding="utf-8")
    assert r'Name: "{app}\_internal"' in script.split("[InstallDelete]")[1].split("[Files]")[0]
    assert "\nAllowCancelDuringInstall=no\n" in script.split("[Languages]")[0]


def test_the_texts_the_wheels_do_not_carry_are_in_the_repo():
    folder = ROOT / "tools" / "installer" / "licenses"
    assert "LESSER GENERAL PUBLIC" in (folder / "LGPL-3.0.txt").read_text(encoding="utf-8")
    assert "GENERAL PUBLIC LICENSE" in (folder / "GPL-3.0.txt").read_text(encoding="utf-8")
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    pyside = lock.split('name = "pyside6"\nversion = "')[1].split('"')[0]
    made_for = (folder / "Qt-third-party.txt").read_text(encoding="utf-8").splitlines()[0]
    assert made_for == f"PySide6 {pyside}"  # refresh with tools/installer/qt_notices.py


def test_the_icon_has_the_sizes_windows_uses():
    with Image.open(ROOT / "lapse" / "lapse.ico") as icon:
        assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= icon.info["sizes"]


@pytest.mark.skipif(sys.platform != "win32", reason="the installed programs are Windows only")
@pytest.mark.parametrize(
    ("program_name", "arguments", "expected"),
    [("Lapse.exe", ["D:\\photos"], ["ui", "D:\\photos"]), ("lapse-cli.exe", ["status"], None)],
)
def test_the_two_programs_start_the_window_or_the_command_line(
    monkeypatch, program_name, arguments, expected
):
    import runpy

    import lapse.__main__ as entry

    started, names = [], []
    monkeypatch.setattr(entry, "main", lambda argv: started.append(argv) or 0)
    # the real one would keep an installed Lapse from being updated while the tests run
    monkeypatch.setattr(
        ctypes.windll.kernel32, "CreateMutexW", lambda _, owned, name: names.append(name)
    )
    monkeypatch.setattr(sys, "executable", program_name)
    monkeypatch.setattr(sys, "argv", [program_name, *arguments])
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(ROOT / "tools" / "installer" / "launch.py"))
    assert ended.value.code == 0
    assert started == [expected]
    script = (ROOT / "tools" / "installer" / "lapse.iss").read_text(encoding="utf-8")
    assert f"\nAppMutex={names[0]}\n" in script
