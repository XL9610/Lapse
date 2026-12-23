"""`factory/bin/gate`: what the approver and the code reviewer used to look for by hand."""

import subprocess
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parent.parent / "factory" / "bin" / "gate"
loader = SourceFileLoader("factory_gate", str(GATE))
gate = module_from_spec(spec_from_loader("factory_gate", loader))
loader.exec_module(gate)

ISSUE = "> Spec: spec/13-x.md；范围 TR-R1–R2、TR-AC1–AC{last}；Blocked by #1\n> TR-AC4 later\n"
SPEC = """- **TR-AC1** [自动]　a
- **TR-AC2** [自动]　b
- **TR-AC3** [footage]　c
- **TR-AC4** [人工]　d
"""
TEST = "def test_a():\n    assert f() == approx(1.0)\n    assert g()\n"
PYPROJECT = '[project]\nname = "x"\nversion = "{version}"\ndependencies = [{deps}]\n'


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        config = ("user.name=x", "user.email=x@example.com", "core.autocrlf=false")
        config = [part for value in config for part in ("-c", value)]
        subprocess.run(["git", *config, *args], cwd=tmp_path, check=True, capture_output=True)

    def change(files):
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "x")
        return tmp_path

    git("init", "-q", "-b", "work")
    change(
        {
            "spec/13-x.md": SPEC,
            "tests/test_a.py": TEST,
            "tests/conftest.py": "",
            "pyproject.toml": PYPROJECT.format(version=1, deps=""),
        }
    )
    git("update-ref", f"refs/remotes/origin/{gate.CONFIG['base_branch']}", "HEAD")
    return change


def test_an_ordinary_change_needs_no_owner(repo):
    folder = repo({"lapse/a.py": "", "pyproject.toml": PYPROJECT.format(version=2, deps="")})
    assert gate.owner_reasons(folder, ISSUE.format(last=2)) == []


@pytest.mark.parametrize("last, item", [(3, "TR-AC3"), (4, "TR-AC4")])
def test_an_item_the_factory_cannot_check_needs_the_owner(repo, last, item):
    reasons = gate.owner_reasons(repo({"a.txt": ""}), ISSUE.format(last=last))
    assert reasons[-1].startswith(item)


@pytest.mark.parametrize(
    "issue, spec",
    [
        ("要做的\n范围：\n- 存系数\n\n验收：TR-AC1 [自动]；TR-AC4（Windows）", ""),
        ("Spec: spec/13-x.md（TR-R1、TR-AC4）", "TR-AC1"),
        ("看不清遮罩", "## Acceptance\n- TR-AC4"),
    ],
)
def test_the_items_are_found_without_a_scope_line(repo, issue, spec):
    reasons = gate.owner_reasons(repo({"a.txt": ""}), issue, spec)
    assert [reason.split()[0] for reason in reasons] == ["TR-AC4"]


def test_ids_with_a_digit_in_the_prefix_are_read():
    assert gate.scope_items("范围 I18N-R1、I18N-AC6–AC7") == ["I18N-AC6", "I18N-AC7"]


@pytest.mark.parametrize(
    "files, reason",
    [
        ({".github/workflows/ci.yml": "x"}, ".github/workflows/ci.yml changed"),
        ({"tests/conftest.py": "x"}, "tests/conftest.py changed"),
        ({"pyproject.toml": PYPROJECT.format(version=1, deps='"y"')}, "dependencies changed"),
    ],
)
def test_ci_dependencies_and_the_test_setup_need_the_owner(repo, files, reason):
    assert gate.owner_reasons(repo(files), "") == [reason]


def test_lines_that_may_weaken_a_test_are_listed(repo):
    folder = repo(
        {
            "tests/test_a.py": "@pytest.mark.footage\ndef test_a():\n"
            "    assert f() == approx(1.0, abs=0.5)\n",
            "tests/test_new.py": "@pytest.mark.skip\ndef test_b(): ...\n",
        }
    )
    assert gate.test_changes(folder) == [
        "tests/test_a.py:1 added: @pytest.mark.footage",
        "tests/test_a.py:3 removed: assert f() == approx(1.0)",
        "tests/test_a.py:3 removed: assert g()",
        "tests/test_a.py:3 added: assert f() == approx(1.0, abs=0.5)",
    ]


@pytest.mark.parametrize(
    "line", ["np.testing.assert_allclose(a, b)", "close(a, b, atol=2)", "f(a, rel = 0.5)"]
)
def test_every_way_to_give_a_tolerance_is_listed(repo, line):
    folder = repo({"tests/test_a.py": TEST + f"    {line}\n"})
    assert gate.test_changes(folder) == [f"tests/test_a.py:4 added: {line}"]


def test_a_deleted_test_file_is_listed(repo):
    folder = repo({"tests/test_b.py": TEST})
    (folder / "tests" / "test_a.py").unlink()
    assert gate.test_changes(repo({})) == ["tests/test_a.py deleted"]


def test_a_changed_test_without_a_weaker_line_is_not_listed(repo):
    assert gate.test_changes(repo({"tests/test_a.py": TEST + "    assert h()\n"})) == []
