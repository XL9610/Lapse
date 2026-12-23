"""The factory's state machine refuses what the owner has to see (Linux only: fcntl)."""

import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

pytest.importorskip("fcntl")
SCRIPT = Path(__file__).resolve().parent.parent / "factory" / "bin" / "job"


@pytest.fixture
def factory(tmp_path, monkeypatch):
    loader = SourceFileLoader("factory_job", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("factory_job", loader))
    monkeypatch.setattr("sys.dont_write_bytecode", True)
    loader.exec_module(module)
    monkeypatch.setattr(module, "JOBS", tmp_path)
    monkeypatch.setattr(module, "run", lambda *a, **k: pytest.fail(f"ran {a}"))
    return module


def job(tmp_path, stage, **files):
    folder = tmp_path / "001-x"
    (folder / "round-1").mkdir(parents=True)
    for name, text in files.items():
        path = folder / ("round-1/checks.md" if name == "checks" else f"{name}.md")
        path.write_text(text, encoding="utf-8")
    return {"id": "001-x", "stage": stage, "round": 1, "issue": 1, "pr": 2, "agents": None}


def test_an_approved_job_with_something_for_the_owner_is_not_merged(factory, tmp_path):
    checks = "GATE: PASS\nOWNER: new dependency; LC-AC6 is a [人工] item\n\n## Checks\n"
    approved = job(tmp_path, "approve", decision="APPROVE\n", checks=checks)
    with pytest.raises(factory.Refused, match="LC-AC6"):
        factory.advance(approved, "merging")


@pytest.mark.parametrize("checks", ["GATE: PASS\nOWNER: none\n\n", "GATE: PASS\n\n"])
def test_an_approved_job_with_nothing_for_the_owner_goes_on(factory, tmp_path, checks, monkeypatch):
    monkeypatch.setattr(factory, "cost_usd", lambda job: 0)
    approved = job(tmp_path, "approve", decision="APPROVE\n", checks=checks)
    factory.advance(approved, "merging")
    assert approved["stage"] == "merging"


def test_intake_without_a_risk_line_is_refused(factory, tmp_path):
    new = job(
        tmp_path, "intake", intake="DECISION: ACCEPT\nSURFACES: none\nRESCOPED: no\n\n## Why\n"
    )
    with pytest.raises(factory.Refused, match="RISK"):
        factory.advance(new, "spec")
