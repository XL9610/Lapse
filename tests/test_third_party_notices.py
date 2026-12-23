"""THIRD-PARTY-NOTICES.md covers every runtime package in uv.lock and every third-party file
under lapse/web/ (#282), so the list cannot fall behind a dependency or a vendored file."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTICES = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
OWN_WEB_FILES = {"index.html", "app.js", "lapse.css", "VERSIONS.md"}


def runtime_packages() -> dict[str, str]:
    """Name and version of every package the project needs at run time on any platform."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {p["name"]: p for p in lock["package"]}
    seen: dict[str, str] = {}
    todo = list(packages["lapse"]["dependencies"])
    done: set[tuple[str, tuple[str, ...]]] = set()
    while todo:
        dep = todo.pop()
        name, extras = dep["name"], tuple(dep.get("extra", ()))
        if (name, extras) in done:
            continue
        done.add((name, extras))
        seen[name] = packages[name]["version"]
        todo += packages[name].get("dependencies", ())
        for extra in extras:  # e.g. pyjwt[crypto] brings cryptography
            todo += packages[name].get("optional-dependencies", {}).get(extra, ())
    return seen


def table_rows() -> dict[str, str]:
    """First and second cell of every table row of the notices."""
    rows = re.findall(r"^\| ([^|]+?) \| ([^|]+?) \|", NOTICES, flags=re.MULTILINE)
    return {first.strip("` "): second.strip() for first, second in rows}


def test_every_runtime_package_is_listed_with_its_locked_version():
    rows = table_rows()
    wanted = runtime_packages()
    assert len(wanted) > 20  # the walk found the real dependency tree
    assert {name: rows.get(name) for name in wanted} == wanted


def test_no_package_is_listed_that_the_lock_file_does_not_have():
    section = NOTICES.split("## 1.")[1].split("## 2.")[0]
    listed = set(re.findall(r"^\| ([a-z0-9][a-z0-9-]*) \|", section, flags=re.MULTILINE))
    assert listed == set(runtime_packages())


def test_every_third_party_file_under_web_is_named():
    files = [p for p in (ROOT / "lapse" / "web").rglob("*") if p.is_file()]
    third_party = [p for p in files if p.name not in OWN_WEB_FILES]
    assert third_party
    missing = [p.relative_to(ROOT).as_posix() for p in third_party]
    assert [m for m in missing if m not in NOTICES] == []


def test_every_named_licence_text_exists():
    named = re.findall(r"`(lapse/web/[^`]*LICENSE[^`]*)`", NOTICES)
    assert named
    assert [n for n in named if not (ROOT / n).is_file()] == []


def test_the_project_declares_mit():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["license"] == "MIT"
    assert (ROOT / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
    assert all((ROOT / name).is_file() for name in project["license-files"])
