"""The read-back report (LC-AC6, LC-AC13): `lapse.core.grading`."""

import copy
import json
import re
from pathlib import Path

import pytest

from lapse.core.grading import GradeChange, diff_params, grade_summary, param_label

FIXTURE = Path(__file__).parent / "fixtures" / "lightcraft" / "develop_get_asshot.json"
BASE = json.loads(FIXTURE.read_text(encoding="utf-8"))["result"]


def leaves(value, prefix=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from leaves(item, f"{prefix}{key}.")
    else:
        yield prefix.removesuffix(".")


def test_diff_params():
    assert diff_params(BASE, copy.deepcopy(BASE)) == []
    new = copy.deepcopy(BASE)
    new["wb"]["temp"] = 1
    new["light"]["exposure"] = 1.5
    assert diff_params(BASE, new) == ["light.exposure", "wb.temp"]
    new = copy.deepcopy(BASE)
    new["masks"] = [{"id": 1}]
    new["curve"]["master"] = [[0, 0], [1, 2]]
    assert diff_params(BASE, new) == ["curve.master", "masks"]
    assert diff_params({"a": {"b": 1}}, {"a": {}, "c": 2}) == ["a.b", "c"]


def test_param_label():
    assert param_label("light.exposure") == "曝光"
    assert param_label("masks") == "蒙版"
    assert param_label("curve.red") == "曲线"
    assert param_label("mixer.aqua.hue") == "混色"
    assert param_label("nothing.known") == "其他参数"


def test_every_fixture_leaf_has_a_chinese_label():
    paths = list(leaves(BASE))
    assert len(paths) > 100
    for path in paths:
        assert re.fullmatch(r"[^A-Za-z.]+", param_label(path)), path


def test_grade_summary():
    assert grade_summary([]) == "没有变化"
    one = GradeChange("DSC0004.ARW", ("light.exposure", "wb.temp"))
    assert grade_summary([one]) == "DSC0004的曝光、色温"
    two = GradeChange("DSC0010.ARW", ("light.contrast",))
    assert grade_summary([one, two]) == "DSC0004的曝光、色温，DSC0010的对比度"
    big = GradeChange(
        "DSC0001.ARW",
        ("light.exposure", "wb.temp", "light.contrast", "color.vibrance", "effects.dehaze"),
    )
    text = grade_summary([big, two, one])
    assert (
        text == "DSC0001的自然饱和度、去朦胧、对比度和另外 2 项，"
        "DSC0010的对比度，共 3 个关键帧有改动"
    )
    assert grade_summary([big, two, one], frames=1, labels=2) == (
        "DSC0001的自然饱和度、去朦胧和另外 3 项，共 3 个关键帧有改动"
    )
    dup = GradeChange("DSC0002.ARW", ("curve.red", "curve.blue"))
    assert grade_summary([dup]) == "DSC0002的曲线"


def test_the_windows_recipes_are_registered_and_name_their_env_variable(monkeypatch, capsys):
    import importlib.util

    root = Path(__file__).parent.parent
    spec = importlib.util.spec_from_file_location("review", root / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    for key, env in (
        ("LC-AC6", "LAPSE_FOOTAGE_FUJI_SUNSET"),
        ("LC-AC9", "LAPSE_FOOTAGE_SKYTREE_SUNRISE"),
    ):
        assert key in review.RECIPES
        monkeypatch.delenv(env, raising=False)
        monkeypatch.setattr("lapse.env.load_env_local", lambda: None)
        with pytest.raises(SystemExit, match=env):
            review.RECIPES[key]()
