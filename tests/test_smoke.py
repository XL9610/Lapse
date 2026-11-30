"""Smoke: the package imports and starts without a display (no PySide6 import)."""

import csv
import re
import subprocess
import sys
from pathlib import Path

import lapse
import lapse.core

ROOT = Path(__file__).resolve().parent.parent


def test_imports():
    assert lapse.__version__
    assert lapse.core.__doc__


def test_entry_point_runs():
    out = subprocess.run(
        [sys.executable, "-m", "lapse", "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert out.stdout.strip() == f"lapse {lapse.__version__}"


def test_core_does_not_import_qt():
    """OV-AC4."""
    qt_import = re.compile(r"^\s*(import|from)\s+PySide6\b", re.M)
    offenders = [
        p.relative_to(ROOT).as_posix()
        for p in (ROOT / "lapse" / "core").rglob("*.py")
        if qt_import.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_fixtures_present(fixtures_dir):
    """The reference answers from spec/92 §4 are committed and readable."""
    expected = {"fuji_sunset": 1045, "skytree_sunrise": 302, "fuji_moonset": 522}
    for name, count in expected.items():
        with open(fixtures_dir / "footage" / name / "frames.csv", encoding="utf-8") as f:
            assert sum(1 for _ in csv.DictReader(f)) == count
    assert (fixtures_dir / "lightcraft" / "version.json").exists()
