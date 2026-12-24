"""LightCraft read-back and structure check: LC-AC1, LC-AC2 (spec 12 LC-R5, LC-R8)."""

import copy
import json
import subprocess
from pathlib import Path

import pytest

from lapse import guard
from lapse.lightcraft import (
    LightCraftFormatError,
    compare_read_backs,
    read_back,
)

CLI = "/opt/lightcraft/lightcraft-cli"
LIB = "/proj/library"


@pytest.fixture(autouse=True)
def _cli(monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", "/opt/lightcraft/lightcraft")


def _load(fixtures_dir, name):
    return json.loads((fixtures_dir / "lightcraft" / name).read_text("utf-8"))


class Runner:
    def __init__(self, catalog, develop, returncode=0):
        self.catalog = catalog
        self.develop = develop  # id -> envelope
        self.returncode = returncode
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        command = args[4]
        if command == "catalog.query":
            out = self.catalog
        else:
            assert command == "develop.get"
            out = self.develop[json.loads(args[5])["id"]]
        stdout = (json.dumps(out) + "\n").encode()
        return subprocess.CompletedProcess(args, self.returncode, stdout, b"")


@pytest.fixture
def envs(fixtures_dir):
    return (
        _load(fixtures_dir, "catalog_query.json"),
        _load(fixtures_dir, "develop_get_custom.json"),
        _load(fixtures_dir, "develop_get_asshot.json"),
    )


def _runner(envs):
    catalog, custom, asshot = envs
    return Runner(catalog, {1: custom, 2: asshot})


def test_read_back_values(envs, tmp_path):
    """LC-AC1: ids and parsed values match the fixtures; the whole result is kept."""
    runner = _runner(envs)
    got = read_back(LIB, ["DSC00180.ARW", "DSC00163.ARW"], tmp_path, runner=runner)
    assert got.state == "ok"
    first, second = got.gradings["DSC00180.ARW"], got.gradings["DSC00163.ARW"]
    assert (first.id, second.id) == (1, 2)
    assert (first.exposure, first.contrast) == (-0.4, 0.0)
    assert (first.wb.mode, first.wb.temp, first.wb.tint) == ("custom", 4800.0, 4.0)
    assert second.wb.mode == "asShot"
    assert first.result == envs[1]["result"]
    assert second.result == envs[2]["result"]
    assert set(first.result) >= set(envs[1]["result"])


def test_call_shape(envs, tmp_path):
    runner = _runner(envs)
    read_back(LIB, ["DSC00180.ARW", "DSC00163.ARW"], tmp_path, runner=runner)
    assert len(runner.calls) == 3
    for args, kwargs in runner.calls:
        assert isinstance(args, list)
        assert [str(a) for a in args[:4]] == [str(Path(CLI)), "run", "--library", LIB]
        assert list(kwargs["outputs"]) == [] and kwargs["cwd"] == tmp_path
    assert runner.calls[1][0][5] == '{"id": 1}'


def test_warnings_and_scale_kept(envs, tmp_path):
    catalog, custom, asshot = envs
    custom = copy.deepcopy(custom)
    custom["result"]["warnings"] = ["w"]
    custom["result"]["wb"]["scale"] = [1.0, 1.0, 1.0]
    got = read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=Runner(catalog, {1: custom}))
    grading = got.gradings["DSC00180.ARW"]
    assert grading.result["warnings"] == ["w"]
    assert grading.wb.scale == [1.0, 1.0, 1.0]
    assert grading.result == custom["result"]


def _mutate_light_str(r):
    r["light"]["exposure"] = "1"


def _mutate_wb_list(r):
    r["wb"] = []


def _remove_known(r):
    del r["masks"]


def _remove_light(r):
    del r["light"]["contrast"]


def _unknown(r):
    r["surprise"] = 1


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (_mutate_light_str, "light.exposure"),
        (_mutate_wb_list, "wb"),
        (_remove_known, "masks"),
        (_remove_light, "light.contrast"),
        (_unknown, "surprise"),
    ],
)
def test_unknown_develop_structure(envs, tmp_path, mutate, field):
    """LC-AC2: an unknown structure names the command and the field."""
    catalog, custom, _ = envs
    custom = copy.deepcopy(custom)
    mutate(custom["result"])
    with pytest.raises(LightCraftFormatError, match="develop.get") as error:
        read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=Runner(catalog, {1: custom}))
    assert field in str(error.value)
    assert isinstance(error.value, ValueError)


def test_unknown_catalog_structure(envs, tmp_path):
    catalog, custom, _ = envs
    catalog = copy.deepcopy(catalog)
    catalog["result"]["photos"][0]["id"] = "1"
    with pytest.raises(LightCraftFormatError, match=r"catalog\.query.*photos\[0\]\.id"):
        read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=Runner(catalog, {1: custom}))


def test_duplicate_and_missing_file_name(envs, tmp_path):
    catalog, custom, _ = envs
    dup = copy.deepcopy(catalog)
    dup["result"]["photos"][1]["fileName"] = "DSC00180.ARW"
    with pytest.raises(LightCraftFormatError, match="DSC00180.ARW"):
        read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=Runner(dup, {1: custom}))
    with pytest.raises(LightCraftFormatError, match="NOPE.ARW"):
        read_back(LIB, ["NOPE.ARW"], tmp_path, runner=Runner(catalog, {}))


def test_failed_commands(envs, tmp_path):
    catalog, custom, _ = envs
    with pytest.raises(LightCraftFormatError, match="catalog.query"):
        read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=Runner(catalog, {}, returncode=1))
    bad = {"command": "catalog.query", "ok": False, "error": "x"}
    with pytest.raises(LightCraftFormatError, match="catalog.query"):
        read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=Runner(bad, {}))
    bad_dev = {"command": "develop.get", "ok": False}
    with pytest.raises(LightCraftFormatError, match="develop.get"):
        read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=Runner(catalog, {1: bad_dev}))


def test_not_configured(monkeypatch, tmp_path):
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI")

    def fail(*args, **kwargs):
        pytest.fail("the runner was called")

    got = read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=fail)
    assert got.state == "not_configured"
    assert "未配置" in got.message


def test_compare(envs, tmp_path):
    names = ["DSC00180.ARW", "DSC00163.ARW"]
    old = read_back(LIB, names, tmp_path, runner=_runner(envs))
    same = read_back(LIB, names, tmp_path, runner=_runner(envs))
    assert not compare_read_backs(old, same)
    assert compare_read_backs(None, same).changes == {}
    catalog, custom, asshot = copy.deepcopy(envs)
    custom["result"]["light"]["exposure"] = 0.5
    new = read_back(LIB, names, tmp_path, runner=Runner(catalog, {1: custom, 2: asshot}))
    assert compare_read_backs(old, new).changes == {"DSC00180.ARW": ("light.exposure",)}


def _renamed(envs, *file_names):
    """The catalog with its photos named `file_names` in order, the develop results kept by id."""
    catalog, custom, asshot = copy.deepcopy(envs)
    catalog["result"]["photos"] = catalog["result"]["photos"][: len(file_names)]
    catalog["result"]["total"] = len(file_names)  # the real command says how many there are
    for photo, name in zip(catalog["result"]["photos"], file_names, strict=True):
        photo["fileName"] = name
    return catalog, {1: custom, 2: asshot}


def test_windows_matches_a_case_only_rename(envs, tmp_path, monkeypatch):
    """LC-AC23: the catalog keeps `F1.ARW`; Lapse's name is `F1.arw`."""
    monkeypatch.setattr(guard, "WINDOWS", True)
    catalog, develop = _renamed(envs, "F1.ARW")
    runner = Runner(catalog, develop)
    got = read_back(LIB, ["F1.arw"], tmp_path, runner=runner)
    assert list(got.gradings) == ["F1.arw"]
    assert got.gradings["F1.arw"].file_name == "F1.arw"
    assert got.gradings["F1.arw"].id == 1
    assert [json.loads(a[5]) for a, _ in runner.calls if a[4] == "develop.get"] == [{"id": 1}]


def test_windows_duplicate_under_the_rule(envs, tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", True)
    catalog, develop = _renamed(envs, "F1.ARW", "F1.arw")
    with pytest.raises(LightCraftFormatError, match="文件名 F1.arw 在图库中出现多次"):
        read_back(LIB, ["F1.arw"], tmp_path, runner=Runner(catalog, develop))


def test_other_systems_keep_exact_names(envs, tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", False)
    catalog, develop = _renamed(envs, "F1.ARW")
    with pytest.raises(LightCraftFormatError, match="图库中没有关键帧 F1.arw"):
        read_back(LIB, ["F1.arw"], tmp_path, runner=Runner(catalog, develop))
    both, develop = _renamed(envs, "F1.ARW", "F1.arw")
    got = read_back(LIB, ["F1.ARW", "F1.arw"], tmp_path, runner=Runner(both, develop))
    assert (got.gradings["F1.ARW"].id, got.gradings["F1.arw"].id) == (1, 2)


def test_compare_matches_previous_by_the_rule(envs, tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", False)
    old = read_back(LIB, ["DSC00180.ARW"], tmp_path, runner=_runner(envs))
    catalog, custom, asshot = copy.deepcopy(envs)
    custom["result"]["light"]["exposure"] = 0.5
    catalog["result"]["photos"][0]["fileName"] = "dsc00180.arw"
    new = read_back(LIB, ["dsc00180.arw"], tmp_path, runner=Runner(catalog, {1: custom, 2: asshot}))
    assert compare_read_backs(old, new).changes == {}
    monkeypatch.setattr(guard, "WINDOWS", True)
    assert compare_read_backs(old, new).changes == {"dsc00180.arw": ("light.exposure",)}
