"""Step 3 rates the keyframes 4 stars in LightCraft's library (LC-R13, LC-AC14)."""

import json
import subprocess
from pathlib import Path

import pytest

from lapse.lightcraft import edit_in_lightcraft, import_frames, rate_keyframes
from tests.lc_libraries import catalog_answer

CLI = "/opt/lightcraft/lightcraft-cli"
APP = "/opt/lightcraft/lightcraft"
LIB = "/proj/library"


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", APP)


class Runner:
    def __init__(self, library_ids=(1, 2, 3, 4), fail_rate=None):
        self.calls = []
        self.library_ids = library_ids
        self.fail_rate = fail_rate
        self.rate_calls = 0

    def __call__(self, args, **kwargs):
        self.calls.append(args)
        if args[0] == Path(APP):
            return subprocess.CompletedProcess(args, 0, b"", b"")
        command = args[4]
        result = {}
        code = 0
        if command == "library.import":
            result = {
                "imported": [1, 2],
                "duplicates": [{"existing": 3, "path": "x", "reason": "path"}],
                "failed": [],
                "scanned": 3,
                "sidecars": 0,
            }
        elif command == "library.xmpPreferences":
            result = {"autoWrite": False}
        elif command == "catalog.query":
            listed = [{"id": i, "fileName": f"{i}.ARW"} for i in self.library_ids]
            result = catalog_answer(listed, json.loads(args[5]) if len(args) > 5 else {})
        rating = command == "photo.rate"
        self.rate_calls += rating
        failing = rating and self.rate_calls > 1  # the first one clears the stars of the import
        if failing and self.fail_rate == "exit":
            code = 1
        envelope = {
            "ok": not (failing and self.fail_rate == "ok"),
            "result": result,
        }
        stdout = (json.dumps(envelope) + "\n").encode()
        return subprocess.CompletedProcess(args, code, stdout, b"")

    def named(self, command):
        return [c for c in self.calls if c[0] != Path(APP) and c[4] == command]

    def rates(self):
        return [json.loads(c[5]) for c in self.named("photo.rate")]


def test_rates_union_and_resets_only_imported(cli, tmp_path):
    runner = Runner()
    got = edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.rating_error is None
    assert runner.rates() == [
        {"rating": 0, "ids": [1, 2]},  # the import clears what an `.xmp` brought, imported only
        {"rating": 4, "ids": [1, 2, 3]},
        {"rating": 0, "ids": [4]},
    ]
    resets = [json.loads(c[5])["ids"] for c in runner.named("develop.reset")]
    assert resets == [[1, 2]]


def test_no_zero_call_when_all_are_keyframes(cli, tmp_path):
    runner = Runner(library_ids=(1, 2, 3))
    edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert runner.rates() == [{"rating": 0, "ids": [1, 2]}, {"rating": 4, "ids": [1, 2, 3]}]


def test_commands_and_library(cli, tmp_path):
    runner = Runner()
    edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    cli_calls = [c for c in runner.calls if c[0] != Path(APP)]
    assert {c[4] for c in cli_calls} <= {
        "library.xmpPreferences",
        "library.import",
        "develop.reset",
        "catalog.query",
        "photo.rate",
    }
    for c in runner.named("photo.rate") + runner.named("catalog.query"):
        assert c[1:4] == ["run", "--library", LIB]


@pytest.mark.parametrize("mode", ["exit", "ok"])
def test_rating_failure_still_launches(cli, tmp_path, mode):
    runner = Runner(fail_rate=mode)
    got = edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert runner.calls[-1][0] == Path(APP)
    assert got.state == "ok" and got.rating_error and "photo.rate" in got.rating_error


def test_import_alone_gives_no_star(cli, tmp_path):
    runner = Runner()
    import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert runner.rates() == [{"rating": 0, "ids": [1, 2]}]  # only the imported ones, only 0


def test_not_configured_makes_no_call(monkeypatch, tmp_path):
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    runner = Runner()
    rate_keyframes(LIB, [1], tmp_path, runner=runner)
    assert runner.calls == []


def test_review_recipe_registered_and_needs_env(monkeypatch, tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "review_tool", Path(__file__).parent.parent / "tools" / "review.py"
    )
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    assert "LC-AC15" in review.RECIPES
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.delenv("LAPSE_FOOTAGE_SKYTREE_SUNRISE", raising=False)
    with pytest.raises(SystemExit, match="LAPSE_FOOTAGE_SKYTREE_SUNRISE"):
        review.lc_ac15()
