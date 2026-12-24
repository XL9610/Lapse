"""Repo rules that used to be prose in CLAUDE.md, checked on the source instead.

Each test names the rule it replaces. `tests/test_guard.py` already checks that only
`lapse/guard.py` changes the filesystem or starts a program (PRJ-AC4), and `tests/test_smoke.py`
that `lapse/core/` has no Qt import (OV-AC4).
"""

import ast
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE_DIRS = ("lapse", "tests", "tools")
# a drive letter path, a user's home folder or a WSL drive mount
LOCAL_PATH = re.compile(
    r"^[A-Za-z]:[\\/]|/home/[^/<]|/Users/[^/<]|[\\/]Users[\\/][^\\/<]|^/mnt/[a-z]/"
)
# path-like test data that names no real machine: example drives and placeholder users
EXAMPLE_PATHS = re.compile(
    r"^[A-Za-z]:[\\/](Timelapse|项目|x\b|out\b|tmp\b|photos\b|a\b|b\b)", re.I
)


def sources(*folders):
    for folder in folders:
        for path in sorted((ROOT / folder).rglob("*.py")):
            yield path, ast.parse(path.read_text(encoding="utf-8"), str(path))


def imported(tree):
    """Top-level package names a module imports, wherever the statement is."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add((node.module or "").split(".")[0])
    return names


def rel(path):
    return path.relative_to(ROOT).as_posix()


def test_only_the_window_module_imports_qt():
    """`lapse/app.py` is the only module of `lapse/` that imports PySide6."""
    assert [rel(p) for p, tree in sources("lapse") if "PySide6" in imported(tree)] == [
        "lapse/app.py"
    ]


def test_the_command_line_and_the_headless_modules_load_without_qt():
    """`import lapse`, `run`, `status`, `mcp` and the Qt-free UI modules never load PySide6."""
    modules = (
        "lapse, lapse.__main__, lapse.headless, lapse.mcp_server, lapse.ui_state, lapse.ui_session"
    )
    code = f"import sys, {modules}; print('PySide6' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", cwd=ROOT
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"


def test_the_build_tools_have_fixed_versions():
    """INS-R9: hatchling runs in the release build and `uv.lock` does not pin it by itself."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pinned = project["tool"]["uv"]["build-constraint-dependencies"]
    assert all(re.fullmatch(r"[\w.-]+==[\w.]+", item) for item in pinned)
    assert set(project["build-system"]["requires"]) <= {item.split("==")[0] for item in pinned}


def test_nothing_imports_the_prototype_or_the_design_canvas():
    """`reference/` and `ui/` are read-only sources to port from, never imported or tested."""
    hits = [rel(p) for p, tree in sources(*CODE_DIRS) if imported(tree) & {"reference", "ui"}]
    assert hits == []


def test_only_updates_py_uses_the_network():
    """UI-R27: one module can open a connection, and only it can be asked to."""
    network = {"urllib", "http", "socket", "ssl", "ftplib", "smtplib", "requests", "httpx"}
    hits = [rel(p) for p, tree in sources("lapse") if imported(tree) & network]
    assert hits == ["lapse/updates.py"]
    window = (ROOT / "lapse" / "app.py").read_text(encoding="utf-8")
    assert "QtNetwork" not in window


def test_only_env_py_names_the_env_local_file():
    """`lapse/env.py` `load_env_local` is the only loader of `.env.local` in `lapse/`."""
    hits = [
        rel(p)
        for p, tree in sources("lapse")
        if any(isinstance(n, ast.Constant) and n.value == ".env.local" for n in ast.walk(tree))
    ]
    assert hits == ["lapse/env.py"]


def test_only_export_py_looks_for_ffmpeg():
    """OV-R3: `lapse/export.py` is the one module that finds and calls ffmpeg."""
    hits = [
        rel(p)
        for p, tree in sources("lapse")
        if any(isinstance(n, ast.Attribute) and n.attr == "which" for n in ast.walk(tree))
    ]
    assert hits == ["lapse/export.py"]


def local_paths(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            for part in node.value.split():
                part = part.strip("\"'`()[]{},;")
                if LOCAL_PATH.search(part) and not EXAMPLE_PATHS.search(part):
                    yield f"{node.lineno}: {part}"


def test_the_example_settings_name_only_variables_that_are_read():
    """Spec 92 §1: `.env.example` is the list the owner fills in; a renamed variable goes stale."""
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    code = "\n".join(ast.unparse(tree) for _, tree in sources(*CODE_DIRS))
    names = re.findall(r"^(\w+)=", example, re.M)
    assert names and [name for name in names if f"'{name}'" not in code] == []


def test_no_local_path_in_the_program():
    """OV-R4: no drive letter or local path in `lapse/` and `tools/` (`.env.local` has them)."""
    hits = [f"{rel(p)}:{hit}" for p, tree in sources("lapse", "tools") for hit in local_paths(tree)]
    assert hits == []


def test_no_home_folder_of_a_real_user_in_test_data():
    """Test data names no real machine: no `/home/<name>` or `C:\\Users\\<name>` path."""
    home = re.compile(r"/home/[^/<\s]|[\\/]Users[\\/][^\\/<\s]")
    hits = []
    for path, tree in sources("tests"):
        if path.name == "test_repo_rules.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if home.search(node.value):
                    hits.append(f"{rel(path)}:{node.lineno}")
    assert hits == []


def test_the_home_folder_is_a_temp_folder_in_every_test():
    """Tests never read or write under the user's home; child processes inherit the temp one."""
    home = Path.home().resolve()
    assert home == Path(os.environ["HOME"]).resolve() == Path(os.environ["USERPROFILE"]).resolve()
    assert not (home / ".lapse").exists() and "pytest" in home.as_posix()


def test_claude_md_stays_short():
    """Root instructions hold only what no check can catch; a rule that can be tested is a test.

    A blinded ablation on 2026-12-07 (two real tickets, three replicates each) found no gain from
    the 44 KB of module descriptions or from a 2 KB rule list over these few lines.
    """
    size = len((ROOT / "CLAUDE.md").read_bytes())
    assert size <= 1024, f"CLAUDE.md is {size} bytes: turn the rule into a test or put it in spec/"
