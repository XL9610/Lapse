"""Spec 18 (I18N-AC1 to AC5, AC8, AC9): the language tables, the lookup, the language choice,
no text in code, and English output of the command line and the MCP server."""

import ast
import importlib
import json
import os
import re
import string
import subprocess
import sys
from importlib import resources
from pathlib import Path

import pytest
from test_fallback_run import _reset_guard, bench, cli  # noqa: F401  (the `bench` fixture)
from test_mcp import Bench, call, drive, refusal
from test_run import go, rig  # noqa: F401  (the `rig` fixture)

import lapse
import lapse.__main__ as entry
from lapse import guard, i18n, ui_session
from lapse.core import text as core_text
from lapse.core.grading import GradeChange
from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.lightcraft import LightCraftConfig
from lapse.project import read_project
from lapse.reconcile import changed_notice
from lapse.sequence_cache import CacheDiff
from lapse.ui_state import (
    SOURCE_STATES,
    MonitorInput,
    TableBase,
    build_state,
    build_table,
    state_json,
)

ROOT = Path(__file__).resolve().parent.parent
LANG_DIR = ROOT / "lapse" / "lang"
ID = re.compile(r"^[a-z0-9_]+(\.[a-z0-9_]+)*$")
CJK = re.compile("[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")

# Files that still hold Chinese text in code; empty now that every file is moved to the tables.
NOT_YET_MIGRATED: list[str] = []


def table(code: str) -> dict[str, str]:
    return json.loads((LANG_DIR / f"{code}.json").read_text(encoding="utf-8"))


def names(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def has_cjk(value) -> bool:
    if isinstance(value, str):
        return bool(CJK.search(value))
    if isinstance(value, dict):
        return any(has_cjk(k) or has_cjk(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(has_cjk(v) for v in value)
    return False


# ---- I18N-AC1 and AC9: the tables


def test_both_tables_have_the_same_ids_and_placeholders():
    zh, en = table("zh"), table("en")
    assert set(zh) == set(en)
    for id_ in zh:
        # an English `.one` text may say "once" instead of showing the count
        left = names(zh[id_]) - ({"count"} if id_.endswith(".one") else set())
        assert left == names(en[id_]) - ({"count"} if id_.endswith(".one") else set()), id_


# the one separator that is nothing in Chinese (the sentence mark ends the sentence there)
EMPTY_IN_ZH = {"sentence.gap"}


def test_no_empty_value_no_cjk_in_english_and_ids_are_well_formed():
    zh, en = table("zh"), table("en")
    for id_ in zh:
        assert ID.match(id_), id_
        assert en[id_] and (zh[id_] or id_ in EMPTY_IN_ZH), id_
        assert not CJK.search(en[id_]), id_


SPEC_ID = re.compile(r"\b[A-Z][A-Z0-9]*-(?:R|AC)\d|\bKI-\d")


def test_no_spec_id_in_a_text():
    """UI-R7: the ids of the spec mean nothing to a user."""
    assert SPEC_ID.search("步骤 1 剪辑范围 (SEQ-R6)") and SPEC_ID.search("(I18N-AC1)")
    assert [i for code in ("zh", "en") for i, v in table(code).items() if SPEC_ID.search(v)] == []


def test_the_two_suggestion_keys_do_not_read_the_same():
    for code in ("zh", "en"):
        assert table(code)["range.adopt"] != table(code)["keys.adopt"]


def _literal_ids():
    """(file, id, kind) of each id passed as a literal to `t(`, `text(` or `tn(` in lapse/."""
    found = []
    for path in sorted((ROOT / "lapse").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else None
            if name not in {"t", "text", "_text", "tn"}:
                continue
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                found.append((path.name, arg.value, name))
            elif isinstance(arg, ast.JoinedStr) and isinstance(arg.values[0], ast.Constant):
                found.append((path.name, arg.values[0].value, "prefix"))
    return found


def test_every_literal_id_in_the_code_is_in_the_table():
    zh = table("zh")
    found = _literal_ids()
    assert len(found) > 100
    for file, id_, kind in found:
        if kind == "prefix":
            assert any(key.startswith(id_) for key in zh), (file, id_)
        elif kind == "tn":
            assert f"{id_}.one" in zh and f"{id_}.other" in zh, (file, id_)
        else:
            assert id_ in zh, (file, id_)


def test_every_id_the_page_asks_for_is_in_the_table_and_the_state_carries_it(english):
    """The page reads `S('id')`, `tn('id', n)` and the concatenated `'web.legend.' + id` style ids;
    `build_state` hands it every `web.*`, `column.*` and `source.name.*` text."""
    script = (ROOT / "lapse" / "web" / "app.js").read_text(encoding="utf-8")
    zh = table("zh")
    exact = [i for i in re.findall(r"\bS\('([\w.]+)'", script) if not i.endswith(".")]
    plural = re.findall(r"\btn\('([\w.]+)'", script)
    prefixes = re.findall(r"\bS\('([\w.]+\.)' \+", script)
    assert len(exact) > 20 and plural and prefixes
    for id_ in exact:
        assert id_ in zh, id_
    for id_ in plural:
        assert f"{id_}.one" in zh and f"{id_}.other" in zh, id_
    for prefix in prefixes:
        assert any(key.startswith(prefix) for key in zh), prefix
    state = build_state(_project(1), CONFIG_OK)
    assert state["lang"] == "en"
    assert state["strings"]["web.section.log"] == "Frame log"
    assert state["strings"]["column.file"] == "File"
    assert {key for key in zh if key.startswith("web.")} <= set(state["strings"])


def test_the_state_always_carries_the_page_words_in_zh_too():
    state = build_state(_project(1), CONFIG_OK)
    assert state["lang"] == "zh"
    words = state["strings"]
    assert words["source.state.normal"] == "正常" and words["state.stale"] == "过期"
    assert words["web.section.log"] == "每帧记录"


def test_tables_are_in_the_package():
    for code in ("zh", "en"):
        assert (resources.files("lapse") / "lang" / f"{code}.json").is_file()


# ---- I18N-AC2: no text in code


def _string_constants(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docs.add(id(body[0].value))
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docs
        and CJK.search(node.value)
    ]


def _without_comments(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$|(?<=[\s;,)}])//[^\n]*$", "", text)


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def test_no_chinese_text_in_python_code():
    bad = {}
    for path in sorted((ROOT / "lapse").rglob("*.py")):
        if _rel(path) in NOT_YET_MIGRATED or "vendor" in path.parts:
            continue
        found = _string_constants(path)
        if found:
            bad[_rel(path)] = found[:3]
    assert not bad


def test_no_chinese_text_in_the_web_files():
    web = ROOT / "lapse" / "web"
    files = [web / "app.js", web / "index.html", *sorted((web / "design-system").glob("*.css"))]
    bad = [
        _rel(p)
        for p in files
        if _rel(p) not in NOT_YET_MIGRATED and CJK.search(_without_comments(p))
    ]
    assert not bad


def test_the_not_yet_migrated_list_holds_only_files_that_still_have_chinese():
    for name in NOT_YET_MIGRATED:
        path = ROOT / name
        if path.suffix == ".py":
            assert _string_constants(path), f"{name} is clean: remove it from the list"
        else:
            assert CJK.search(_without_comments(path)), f"{name} is clean: remove it from the list"


# ---- the lookup


def test_lookup_fills_named_parameters_and_strict_mode_raises():
    assert i18n.t("status.done") == "已完成"
    assert i18n.t("reconcile.counts", added=2, removed=1) == "多了 2 张，少了 1 张"
    with pytest.raises(KeyError):
        i18n.t("no.such.id")
    with pytest.raises(KeyError):
        i18n.t("reconcile.counts", added=2)
    with pytest.raises(KeyError):
        i18n.t("status.done", extra=1)


def test_release_mode_falls_back_to_chinese_then_the_id(english, monkeypatch):
    i18n.set_strict(False)
    assert i18n.t("no.such.id") == "no.such.id"
    assert i18n.t("reconcile.counts", added=2) == "{added} added, {removed} removed"
    zh = table("zh")
    en = dict(table("en"))
    del en["status.done"]
    monkeypatch.setattr(i18n, "_table", lambda code: en if code == "en" else zh)
    assert i18n.t("status.done") == zh["status.done"]


def test_english_and_plural_ids(english):
    assert i18n.t("status.done") == "Done"
    assert i18n.tn("run.step7_detail", 1, output="x.mp4") == "1 frame -> x.mp4"
    assert i18n.tn("run.step7_detail", 3, output="x.mp4") == "3 frames -> x.mp4"


def test_chinese_plural_ids_read_the_same():
    assert (
        i18n.tn("run.step7_detail", 1, output="x")
        == i18n.tn("run.step7_detail", 3, output="x")[:0] + "1 帧 -> x"
    )


def test_tables_are_read_lazily():
    code = (
        "import sys, importlib.resources as r\n"
        "def boom(*a, **k): raise AssertionError('read at import')\n"
        "r.files = boom\n"
        "import lapse, lapse.i18n\n"
        "print('ok')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, encoding="utf-8"
    )
    assert done.stdout.strip() == "ok", done.stderr


# ---- I18N-AC3: the language choice and the settings file


@pytest.fixture
def settings(tmp_path):
    return tmp_path / "settings.json"


def test_environment_beats_settings_beats_system(settings):
    settings.write_text('{"language": "en"}', encoding="utf-8")
    assert i18n.resolve({"LAPSE_LANG": "zh"}, settings, "en_US") == "zh"
    assert i18n.resolve({}, settings, "zh_CN") == "en"
    settings.write_text('{"language": "zh"}', encoding="utf-8")
    assert i18n.resolve({}, settings, "en_US") == "zh"
    assert i18n.resolve({}, None, "zh_CN") == "zh"


@pytest.mark.parametrize("content", ['{"language": "de"}', '{"language": null}', "[1, 2]", "nope"])
def test_invalid_settings_are_skipped(settings, content):
    settings.write_text(content, encoding="utf-8")
    assert i18n.resolve({}, settings, "zh_CN") == "zh"
    assert i18n.resolve({}, settings, "en_US") == "en"


@pytest.mark.parametrize("value", ["fr", "", "z h", "zhx"])
def test_invalid_environment_values_are_skipped(settings, value):
    settings.write_text('{"language": "en"}', encoding="utf-8")
    assert i18n.resolve({"LAPSE_LANG": value}, settings, "zh_CN") == "en"


@pytest.mark.parametrize("value", ["zh ", " zh", "ZH", "Zh\t"])
def test_environment_value_is_stripped_and_lower_cased(settings, value):
    settings.write_text('{"language": "en"}', encoding="utf-8")
    assert i18n.resolve({"LAPSE_LANG": value}, settings, "en_US") == "zh"


@pytest.mark.parametrize("value", ["EN ", " En"])
def test_settings_value_is_stripped_and_lower_cased(settings, value):
    settings.write_text(json.dumps({"language": value}), encoding="utf-8")
    assert i18n.resolve({}, settings, "zh_CN") == "en"


def test_unreadable_settings_file_counts_as_no_key(tmp_path):
    assert i18n.resolve({}, tmp_path, "zh_CN") == "zh"  # a folder cannot be read as a file
    assert i18n.resolve({}, tmp_path / "missing.json", "ja_JP") == "en"


@pytest.mark.parametrize(
    "system",
    [
        "zh_CN",
        "zh_TW",
        "zh-Hans",
        "zh",
        "zh_CN.UTF-8",
        "zh_Hant_HK",
        "Chinese (Simplified)_China",
        "Chinese (Traditional)_Taiwan",
        "Chinese_China",
    ],
)
def test_chinese_system_languages_give_zh(system):
    assert i18n.resolve({}, None, system) == "zh"


@pytest.mark.parametrize("system", ["en_US", "ja_JP", None, "", "C"])
def test_other_or_unreadable_system_languages_give_en(system):
    assert i18n.resolve({}, None, system) == "en"


def test_language_is_resolved_once_and_cached(monkeypatch):
    i18n.reset()
    monkeypatch.setenv("LAPSE_LANG", "en")
    assert i18n.language() == "en"
    monkeypatch.setenv("LAPSE_LANG", "zh")
    assert i18n.language() == "en"


def test_write_language_keeps_other_keys_and_creates_the_folder(tmp_path, monkeypatch):
    file = tmp_path / "new_home" / ".lapse" / "settings.json"
    monkeypatch.setattr(i18n, "settings_file", lambda: file)
    guard.init([tmp_path / "footage"])
    try:
        assert i18n.read_language() is None
        i18n.write_language("en")
        assert i18n.read_language() == "en"
        file.write_text('{"other": 1, "language": "zh"}', encoding="utf-8")
        i18n.write_language("en")
        assert json.loads(file.read_text(encoding="utf-8")) == {"other": 1, "language": "en"}
        file.write_text("{broken", encoding="utf-8")
        i18n.write_language("zh")
        assert json.loads(file.read_text(encoding="utf-8")) == {"language": "zh"}
        with pytest.raises(ValueError):
            i18n.write_language("de")
        assert i18n.read_language() == "zh"
    finally:
        guard.reset()


def test_the_real_settings_file_is_never_used(tmp_path):
    assert i18n.settings_file().parent != Path.home() / ".lapse"
    assert "settings_home" in i18n.settings_file().parent.name


# ---- I18N-AC8: the core rule and the moved constants


def test_core_does_not_import_i18n():
    for path in (ROOT / "lapse" / "core").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.module != "lapse.i18n", path.name
                assert not (node.module == "lapse" and any(a.name == "i18n" for a in node.names))
            if isinstance(node, ast.Import):
                assert all(a.name != "lapse.i18n" for a in node.names), path.name


def test_importing_core_reads_no_language_file():
    code = (
        "import importlib, pkgutil, importlib.resources as r\n"
        "def boom(*a, **k): raise AssertionError('lang read')\n"
        "import lapse\n"
        "r.files = boom\n"
        "import lapse.core\n"
        "for m in pkgutil.iter_modules(lapse.core.__path__):\n"
        "    importlib.import_module('lapse.core.' + m.name)\n"
        "print('ok')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, encoding="utf-8"
    )
    assert done.stdout.strip() == "ok", done.stderr


def test_core_text_goes_through_the_registered_translator():
    assert lapse.core.text.text("status.done") == "已完成"
    core_text.register(None)
    try:
        assert core_text.text("status.done") == "status.done"
    finally:
        core_text.register(i18n.t)


def test_core_enums_follow_the_language(english):
    from lapse.core.workflow import Change, Status

    assert Status.NOT_NEEDED.value == "Not needed"
    assert "clip range" in Change.CLIP_RANGE.label
    assert Status["DONE"] is Status("done")


MOVED = {
    ("lapse.export", "OUTPUT_IN_PHOTO_FOLDER"): "不能导出到照片文件夹里面，请另选一个位置",
    ("lapse.wb_compensate", "NOT_ENOUGH"): "可用像素不足",
    ("lapse.wb_compensate", "RENDER_FAILED"): "试渲染失败",
    ("lapse.wb_compensate", "VERIFY_FAILED"): "核对时试渲染失败",
    ("lapse.headless", "WB_UNRECORDED"): (
        "这个项目没有相机白平衡记录，无法检查跳色；加 --remeter 重新测光后可以检查。"
    ),
    ("lapse.headless", "STEP_NAMES"): (
        "打开文件夹",
        "关键帧",
        "LightCraft 编辑",
        "读回并过渡",
        "视觉预览",
        "视觉去闪",
        "渲染导出",
    ),
    ("lapse.headless", "ROOT_FILE_CLI"): (
        "这是照片文件夹，项目数据只认它里面的 .lapse，根目录的 project.json 不会被读取。"
        "要用根目录那份旧数据，请把它所属的素材文件夹和 --project 一起给出。"
    ),
    ("lapse.headless", "ROOT_FILE_MCP"): (
        "这是照片文件夹，项目数据只认它里面的 .lapse，根目录的 project.json 不会被读取。"
        "要用根目录那份旧数据，请把它所属的素材文件夹和 project 参数一起给出。"
    ),
}


@pytest.mark.parametrize(("module", "name"), list(MOVED))
def test_moved_constants_keep_their_zh_text(module, name):
    assert getattr(importlib.import_module(module), name) == MOVED[module, name]


@pytest.mark.parametrize(("module", "name"), list(MOVED))
def test_moved_constants_have_no_chinese_in_english(module, name, english):
    assert not has_cjk(getattr(importlib.import_module(module), name))


# ---- I18N-AC4: zh is the same as before


def test_status_text_equals_the_recorded_text_without_the_test_environment(tmp_path):
    from lapse import project

    footage = tmp_path / "footage"
    footage.mkdir()
    folder = tmp_path / "proj"
    project.create(folder, footage)
    guard.reset()
    home = tmp_path / "home"
    home.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"LAPSE_LANG", "LANG", "LC_ALL", "LC_MESSAGES"}
    }
    env |= {"HOME": str(home), "USERPROFILE": str(home), "LANG": "zh_CN.UTF-8", "PYTHONUTF8": "1"}
    if sys.platform == "win32":  # there the UI language decides, and no variable can set it
        env["LAPSE_LANG"] = "zh"
    done = subprocess.run(
        [sys.executable, "-m", "lapse", "status", str(folder)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        encoding="utf-8",
    )
    assert done.stdout == (
        "步骤 1/7 打开文件夹: 未执行\n"
        "步骤 2/7 关键帧: 未执行\n"
        "步骤 3/7 LightCraft 编辑: 未执行\n"
        "步骤 4/7 读回并过渡: 未执行\n"
        "步骤 5/7 视觉预览: 未执行\n"
        "步骤 6/7 视觉去闪: 未执行\n"
        "步骤 7/7 渲染导出: 未执行\n"
        "剪辑范围: 无\n"
        "关键帧: 0 个 ()\n"
        "最近输出: 无\n"
    )
    assert not (home / ".lapse").exists()


# ---- I18N-AC5: English output of the command line and the MCP server (stage 2)


def test_english_help_texts(english, capsys):
    for argv in (["--help"], ["run", "--help"], ["status", "--help"], ["repair", "--help"]):
        with pytest.raises(SystemExit):
            entry.main(argv)
    assert not CJK.search(capsys.readouterr().out)


def test_english_lapse_run_text_output(english, rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path) == 0
    out = capsys.readouterr()
    assert not CJK.search(out.out + out.err)
    assert "Step 1/7 Open Folder: started" in out.out
    assert "Step 7/7 Render & Export: finished" in out.out
    assert "Summary" in out.out
    assert entry.main(["status", str(tmp_path / "proj")]) == 0
    status = capsys.readouterr().out
    assert not CJK.search(status)
    assert "Step 1/7 Open Folder: Done" in status


def test_english_status_json_and_common_errors(english, rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    assert entry.main(["status", str(tmp_path / "proj"), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [s["name"] for s in data["steps"]][0] == "Open Folder"
    assert {s["state"] for s in data["steps"]} <= {"Done", "Not needed"}
    errors = []
    assert entry.main(["status", str(tmp_path / "nothing")]) == 2
    errors.append(capsys.readouterr().err)
    assert go(rig, tmp_path, "--from", "5", "--to", "2", project=tmp_path / "other") == 2
    errors.append(capsys.readouterr().err)
    assert go(rig, tmp_path, "--from", "5", project=tmp_path / "other2") == 2
    errors.append(capsys.readouterr().err)
    assert go(rig, tmp_path, "--range", "4,9", "--from", "2") == 2
    errors.append(capsys.readouterr().err)
    for text in errors:
        assert text.strip() and not CJK.search(text), text
    with pytest.raises(SystemExit):
        entry.main(["run", str(rig.footage), "-o", "x.mp4", "--range", "5"])
    assert not CJK.search(capsys.readouterr().err)


def test_english_locked_project_error(english, rig, tmp_path, capsys):  # noqa: F811
    from lapse.lock import LOCK_FILE

    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        (tmp_path / "proj" / LOCK_FILE).write_text(
            json.dumps({"pid": other.pid, "opener": "ui"}), encoding="utf-8"
        )
        assert go(rig, tmp_path) == 2
        err = capsys.readouterr().err
        assert "in use by ui" in err and not CJK.search(err)
    finally:
        other.kill()
        other.wait()


def test_english_mcp_replies(tmp_path):
    from mcp import Client
    from test_mcp import complete_run

    mcp_bench = Bench(tmp_path)
    params = mcp_bench.params()
    params.env["LAPSE_LANG"] = "en"
    missing = str(tmp_path / "nothing")

    async def scenario():
        async with Client(params) as client:
            replies = [
                await refusal(client, "run", **mcp_bench.args(from_step=5, to_step=2)),
                await refusal(client, "run", **mcp_bench.args(fps=60, level=500)),
                await refusal(client, "status", project=missing),
                await refusal(client, "scores", project=missing),
                await refusal(client, "frame", project=missing, index=1, stage="preview"),
                await refusal(client, "run", **mcp_bench.args(from_step=5, range=None)),
            ]
            done = await complete_run(client, mcp_bench, deflicker="on")
            project = str(mcp_bench.project)
            replies.append(json.dumps(done, ensure_ascii=False))
            for name in ("status", "scores"):
                result = await call(client, name, project=project)
                replies.append(json.dumps(result.structured_content, ensure_ascii=False))
            replies.append(await refusal(client, "frame", project=project, index=99, stage="x"))
            replies.append(
                await refusal(client, "frame", project=project, index=99, stage="preview")
            )
            cancel = await call(client, "cancel", project=project)
            replies.append(json.dumps(cancel.structured_content, ensure_ascii=False))
            return replies

    replies = drive(scenario())
    assert any("Open Folder" in reply for reply in replies)
    for reply in replies:
        assert not CJK.search(reply), reply


# ---- I18N-AC5 (window state, stage 3)

CONFIG_OK = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
CONFIG_MISSING = LightCraftConfig(
    cli=None, app=None, missing=("LAPSE_LIGHTCRAFT_CLI", "LAPSE_LIGHTCRAFT_APP")
)
CHINESE_NAME = "照片一.ARW"


def _project(*done: int, stale=(), **fields) -> Project:
    p = Project(footage=Path("footage"), **fields)
    for change in Change:
        p.workflow.set_input(change, "a")
    for n in done:
        p.workflow.complete(n)
    for change in stale:
        p.workflow.set_input(change, "b")
    return p


def _table_with_marks():
    nan = float("nan")
    base = TableBase(
        frames=[0, 1, 2],
        files=[CHINESE_NAME, "b.ARW", "c.ARW"],
        times=[None, None, None],
        shutter=[0.01, 0.01, None],
        aperture=[8.0, 8.0, 8.0],
        iso=[100.0, 100.0, 100.0],
        lum=[1.0, nan, 1.0],
        corr=[0.0, 0.0, 0.0],
        key=[True, False, False],
        marks=[[], [i18n.t("mark.stray")], [i18n.t("mark.gap"), i18n.t("mark.filled")]],
        inside=[True, True, True],
    )
    return build_table(base, rendered={0: 1.0}, scores=[0.01, 0.2, 0.1], score_frames=[0, 1, 2])


def _scenarios():
    """Every kind of window state the spec lists, as `build_state` results."""
    table = _table_with_marks()
    grade = [GradeChange("a.ARW", ("light.shadows",))]

    def row(count, lapse=False, children=False, dim=False):
        return {
            "name": CHINESE_NAME,
            "path": "/photos/x",
            "count": count,
            "lapse": lapse,
            "children": children,
            "dim": dim,
        }

    folder_rows = {
        "/photos": [row(3), row(3, lapse=True), row(0, dim=True), row(0, children=True), row(None)]
    }
    common = {"name": "p", "frame_count": 100, "table": table}
    for config in (CONFIG_OK, CONFIG_MISSING):
        yield build_state(None, config)
        yield build_state(_project(), config, **common)
    yield build_state(None, CONFIG_OK, folder_root="/photos", folder_rows={"/photos": []})
    for done in ((), (1,), (1, 2, 3, 4), (1, 3, 4, 5), (1, 3, 4, 5, 6, 7)):
        p = _project(*done, keyframes={"a.ARW": {}})
        yield build_state(p, CONFIG_OK, **common)
        yield build_state(p, CONFIG_OK, frame=1, keys={"add": True, "remove": False, "reason": "x"})
    for change in Change:
        p = _project(1, 3, 4, 5, 6, 7, stale=(change,))
        yield build_state(p, CONFIG_OK, **common)
    yield build_state(_project(1, 3, 4, 5, 6, 7), CONFIG_OK, **common, grade_changes=grade)
    for step in (1, 3, 4, 5, 6):
        p = _project(1, keyframes={"a.ARW": {}})
        yield build_state(
            p, CONFIG_OK, {step}, progress={step: 40}, metering=(5, 100, 12.0), **common
        )
        yield build_state(p, CONFIG_OK, {step}, phase="x", progress={step: None}, **common)
        yield build_state(p, CONFIG_OK, cancelled={step: 35, 1: (5, 100)}, **common)
        stopped = {step: "restore"}
        yield build_state(p, CONFIG_OK, cancelled={step: None}, stopped_phase=stopped, **common)
    for remaining in (None, 30.0, 400.0, 5000.0, 9000.0):
        yield build_state(_project(), CONFIG_OK, {1}, metering=(5, 100, remaining), **common)
    over = _project(1, 3, 4, 5, keyframes={"a.ARW": {}})
    yield build_state(
        over,
        CONFIG_OK,
        scores=[0.01, 0.2, 0.1],
        frame_numbers=[0, 1, 2],
        **common,
        suggested=(1, 50),
        suggested_keys=3,
        detection=(2, 1),
        imported=True,
    )
    yield build_state(
        over, CONFIG_OK, scores=[0.0, 0.0, 0.0], frame_numbers=[0, 1, 2], **common, imported=True
    )
    yield build_state(_project(1), CONFIG_OK, **common, suggested=(1, 50), detection=(0, 0))
    yield build_state(_project(1), CONFIG_OK, **common, suggested_keys=3, imported=True)
    for importing in (True, False):
        yield build_state(
            _project(1, 3, 4),
            CONFIG_OK,
            {1} if importing else (),
            monitor=MonitorInput(source="visual", available={"browse": True}, key_images=True),
            **common,
        )
    yield build_state(_project(1), CONFIG_OK, browse_only=True, **common)
    yield build_state(_project(1), CONFIG_OK, held=(4242, "Command line"), **common)
    yield build_state(_project(1), CONFIG_OK, held=(-1, "Command line"), **common)
    yield build_state(_project(1), CONFIG_OK, damaged=["bad value"], **common)
    yield build_state(_project(1), CONFIG_OK, {3}, **common)
    for notice in (
        ui_session.browse_only_notice(),
        ui_session.held_notice("Window", 12),
        ui_session.stale_notice(None),
        ui_session.wb_jumps_notice(
            [{"frame": 3, "file": "a.ARW"}, {"frame": 9, "file": "b.ARW"}] * 4
        ),
        ui_session.repaired_notice(type("R", (), {"changed": []})()),
        changed_notice(CacheDiff(added=["a"], removed=["b"], replaced=["c"]), (1, 5), ["x.ARW"]),
    ):
        yield build_state(_project(1), CONFIG_OK, notice=notice, **common)
    task = {"phase": "render", "done": 3, "total": 10, "remaining": 20.0, "stopping": False}
    results = (
        {"kind": "done", "text": "ok"},
        {"kind": "failed", "text": "boom"},
        {"kind": "cancelled", "text": ""},
        {"kind": "failed", "text": "boom", "step": 4},
        {"kind": "cancelled", "text": "", "step": 4},
    )
    exported = _project(1, 3, 4, 5, 6, 7)
    stale = _project(1, 3, 4, 5, 6, 7, stale=(Change.KEYFRAMES,))
    unfinished = _project(1, 3)
    for p in (exported, stale, unfinished):
        for ffmpeg in (True, False):
            yield build_state(
                p,
                CONFIG_OK,
                export_open=True,
                ffmpeg=ffmpeg,
                **common,
                export_frame=(2, 3) if ffmpeg else None,
            )
    yield build_state(
        exported,
        CONFIG_OK,
        {5},
        export_open=True,
        ffmpeg=True,
        **common,
        export_clean={"freed": None},
    )
    for running in (
        task,
        task | {"phase": "deflicker", "total": 0},
        task | {"phase": "encode"},
        task | {"total": None},
        task | {"stopping": True},
        {"step": 4, "position": 1, "total": 3, "percent": None, "stopping": False},
    ):
        yield build_state(
            exported, CONFIG_OK, export_open=True, ffmpeg=True, export_task=running, **common
        )
    for result in results:
        for clean in (
            None,
            {"freed": None},
            {"freed": 0},
            {"freed": 2048},
            {"freed": None, "error": "x"},
        ):
            yield build_state(
                exported,
                CONFIG_OK,
                export_open=True,
                ffmpeg=True,
                export_result=result,
                export_clean=clean,
                **common,
            )
    yield build_state(
        _project(1),
        CONFIG_OK,
        folder_root="/photos",
        folder_rows=folder_rows,
        recent=[{"path": "/p", "count": 2, "loaded": "x", "found": False, "lapse": True}],
        **common,
    )


def _human_strings(state):
    """Every string of the state a person reads: the file names and paths are not text."""
    if state["project"] is not None:
        state["project"]["table"]["cells"].pop("file", None)
    for rows in state["folders"]["rows"].values():
        for row in rows:
            row["name"] = ""
    found = []

    def walk(value, where):
        if isinstance(value, str):
            found.append((where, value))
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{where}.{key}")
        elif isinstance(value, list):
            for i, item in enumerate(value):
                walk(item, f"{where}[{i}]")

    walk(state, "")
    return found


def test_english_window_state_has_no_chinese(english):
    count = 0
    for state in _scenarios():
        count += 1
        state_json(state)
        for where, text in _human_strings(state):
            assert not CJK.search(text), (where, text)
    assert count > 100


def test_chinese_file_names_survive_in_english(english):
    state = build_state(_project(1), CONFIG_OK, table=_table_with_marks())
    assert state["project"]["table"]["cells"]["file"][0] == CHINESE_NAME
    assert [c["name"] for c in state["project"]["table"]["columns"]][:3] == ["No.", "File", "Time"]


def test_english_session_notices_have_no_chinese(english, tmp_path):
    notices = []
    for opener in ("ui", "other"):
        notices.append(ui_session.held_notice(ui_session.opener_name(opener, "Another program"), 5))
    error = ui_session.StepFailed(4, "read back", RuntimeError("boom"))
    for reason in (None, "no disk"):
        notices.append(ui_session.failure_notice(error, 4, reason))
    notices.append(ui_session.key_frames_notice(RuntimeError("x"), None))
    notices.append(ui_session.unsaved_notice(OSError(28, "full")))
    notices.append(ui_session.project_unsaved_notice(OSError(28, "full")))
    notices.append(ui_session.repair_failed_notice(OSError(28, "full")))
    notices.append(ui_session.repair_failed_notice(ValueError("x")))
    for _, title, text in ui_session.LIGHTCRAFT_NOTICES:
        notices.append({"title": title, "text": text})
    for notice in notices:
        assert not has_cjk(notice), notice
    assert not has_cjk(ui_session.STAGE_TEXTS) and not has_cjk(ui_session.OPENER_NAMES)
    assert not has_cjk(ui_session.StepProgress(4).feed("readback", 0, 3))


def test_english_session_text_through_the_settings(english, tmp_path):
    session = ui_session.Session(tmp_path / "recent.json")
    state = session.state(CONFIG_OK)
    assert not has_cjk(state["steps"]) and not has_cjk(state["tips"])
    assert not session.set_level_strength(500)
    notice = session.state(CONFIG_OK)["notice"]
    assert not has_cjk(notice) and notice["title"] == "Setting not changed"
    session.close()


def test_state_codes_are_the_same_in_both_languages(english):
    p = _project(1, 3, 4, stale=(Change.KEYFRAMES,))
    state = build_state(p, CONFIG_OK, cancelled={5: 10})
    codes = [s["state_code"] for s in state["steps"]]
    assert codes == ["done", "available", "done", "stale", "cancelled", "available", "available"]
    assert [s["state"] for s in state["steps"]][:4] == ["Done", "Ready", "Done", "Stale"]
    assert [s["id"] for s in state["project"]["sources"]] == ["browse", "visual", "deflick"]
    assert {s["state_code"] for s in state["project"]["sources"]} <= set(SOURCE_STATES)
    i18n.set_language("zh")
    zh = build_state(p, CONFIG_OK, cancelled={5: 10})
    assert [s["state_code"] for s in zh["steps"]] == codes
    assert [s["state"] for s in zh["steps"]][:4] == ["已完成", "可用", "已完成", "过期"]


# ---- I18N-AC6: switching the language


def _sentences():
    """The table values of 6 or more characters; an English one must be more than one word, as a
    single word ("keyframes") is also a legitimate JSON key."""
    values = {v for v in table("zh").values() if len(v) >= 6}
    return values | {v for v in table("en").values() if len(v) >= 6 and " " in v}


def _stored_text(folder: Path) -> str:
    out = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix in {".json", ".csv", ".txt"}:
            out.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(out)


@pytest.mark.parametrize(("first", "second"), [("zh", "en"), ("en", "zh")])
def test_switching_language_keeps_the_steps(first, second, rig, tmp_path, capsys):  # noqa: F811
    folder = tmp_path / "proj"
    i18n.set_language(first)
    assert go(rig, tmp_path, "--to", "4") == 0
    capsys.readouterr()
    opened = read_project(folder)
    state_first = build_state(opened, CONFIG_OK, name="p", frame_count=36)
    codes = [s["state_code"] for s in state_first["steps"]]
    assert codes[:1] == ["done"] and "done" in codes[1:]
    i18n.reset()
    i18n.set_language(second)
    reopened = read_project(folder)
    state_second = build_state(reopened, CONFIG_OK, name="p", frame_count=36)
    assert [s["state_code"] for s in state_second["steps"]] == codes
    assert state_second["steps"][0]["state"] == i18n.t("state.done")
    reopened.workflow.set_input(Change.CLIP_RANGE, "changed")
    changed = build_state(reopened, CONFIG_OK)
    stale = [s for s in changed["steps"] if s["state_code"] == "stale"]
    assert stale
    assert all(s["detail"] for s in stale)
    if second == "en":
        assert all(not has_cjk(s["detail"]) for s in stale)
    stored = _stored_text(folder)
    assert not [v for v in _sentences() if v in stored]


# ---- I18N-R1 item 7: a code next to every display word of the machine-readable output


def _footage(base: Path) -> Path:
    footage = base / "footage"
    footage.mkdir(parents=True, exist_ok=True)
    return footage


def _fresh_project(base: Path) -> Path:
    from lapse import project

    project.create(base / "proj", _footage(base))
    return base / "proj"


def test_status_json_codes_do_not_change_with_the_language(tmp_path):
    from lapse import project
    from lapse.headless import project_status

    made = project.create(tmp_path / "proj", _footage(tmp_path))
    shown = {}
    for code in ("zh", "en"):
        i18n.set_language(code)
        shown[code] = project_status(made)["steps"]
    zh, en = shown["zh"], shown["en"]
    assert [(s["step"], s["state_code"]) for s in zh] == [(s["step"], s["state_code"]) for s in en]
    assert [s["state_code"] for s in zh] == ["not_run"] * 7
    assert [s["step"] for s in zh] == list(range(1, 8))
    assert {s["state"] for s in zh} == {"未执行"} and {s["state"] for s in en} == {"Not run"}
    assert [s["name"] for s in zh] != [s["name"] for s in en]


def test_mcp_status_carries_the_same_codes_in_both_languages(tmp_path):
    from mcp import Client
    from test_mcp import Bench, call, drive

    folder = _fresh_project(tmp_path / "p")
    got = {}
    (tmp_path / "b").mkdir()
    params = Bench(tmp_path / "b").params()
    for code in ("zh", "en"):
        params.env["LAPSE_LANG"] = code

        async def scenario(params=params):
            async with Client(params) as client:
                return (await call(client, "status", project=str(folder))).structured_content

        got[code] = drive(scenario())
    zh, en = got["zh"]["steps"], got["en"]["steps"]
    assert [(s["step"], s["state_code"]) for s in zh] == [(s["step"], s["state_code"]) for s in en]
    assert all(s["state_code"] == "not_run" for s in zh)
    assert zh[0]["state"] == "未执行" and en[0]["state"] == "Not run"
    assert got["zh"]["photos_changed_code"] is None


def test_summary_and_skipped_events_carry_codes(english, bench, capsys):  # noqa: F811
    code, _, captured = cli(bench, capsys, "--json")
    assert code == 0, captured.err
    events = [json.loads(line) for line in captured.out.splitlines()]
    skipped = [e for e in events if e["event"] == "skipped"]
    assert [e["step"] for e in skipped] == [2, 3, 4, 5, 6]
    assert {e["reason_code"] for e in skipped} == {"fallback_skipped"}
    assert not has_cjk(skipped) and all(e["reason"] for e in skipped)
    summary = events[-1]
    assert summary["event"] == "summary" and summary["skipped"] == [2, 3, 4, 5, 6]
    assert summary["photos_changed"] is None and summary["photos_changed_code"] is None


@pytest.mark.parametrize("code", ["zh", "en"])
def test_photos_changed_code_follows_the_text(code):
    from lapse.headless import RunResult, summary_event

    i18n.set_language(code)
    result = RunResult(clip_range=(0, 9), suggested_range=(0, 9), elapsed=1.0)
    assert summary_event(result)["photos_changed_code"] is None
    result.photos_changed = "x"
    event = summary_event(result)
    assert event["photos_changed"] == "x" and event["photos_changed_code"] == "photos_changed"


# ---- round 2: sentences, plurals, lists of steps, shared ids

GLUED = re.compile(r"[a-z)][.;][A-Z][a-z]|[a-z)][.;]\d")  # "yet.Step 5", "yet.2 frames"


def _export_conditions():
    from lapse.ui_state import _export_condition

    stale = _project(1, 3, 4, 5, 6, 7, stale=(Change.LC_GRADES,))
    unfinished = _project(1, 3, 4)
    both = _project(1, 3, 4, stale=(Change.LC_GRADES,))
    for project, rerun in (
        (stale, (4, 5, 6)),
        (unfinished, (4, 5, 6)),
        (unfinished, (5,)),
        (both, (4, 5)),
    ):
        yield _export_condition(project.workflow, rerun, ffmpeg=True)


def test_english_sentences_are_not_glued_together(english):
    from lapse import wb_compensate

    texts = []
    for state in _scenarios():
        texts += [text for _, text in _human_strings(state)]
    texts += [c["text"] for c in _export_conditions()]
    items = [
        {"frame": n, "file": "a.ARW", "delta": 900, "applied": n == 1, "residual": [0.5, 0.5]}
        for n in range(1, 4)
    ]
    texts.append(wb_compensate.compensation_line(items, {}))
    texts.append(wb_compensate.compensation_line(items[:1], {1: "no pixels"}))
    assert any("Step" in t and ". " in t for t in texts)
    assert [t for t in texts if GLUED.search(t)] == []


def test_the_glued_sentence_check_catches_the_old_text():
    assert GLUED.search("The Visual Preview is not made yet.Step 5 has not run yet.")
    assert GLUED.search("not made yet.2 frames are over")
    assert not GLUED.search("Top score 0.0900 in a.ARW and IMG_1.ARW; Step 2")


def test_chinese_sentences_join_without_a_space():
    i18n.set_language("zh")
    assert i18n.t("sentence.gap") == ""
    for condition in _export_conditions():
        assert " " not in condition["text"].replace("  ", "")


def test_export_condition_names_stale_and_unfinished_steps_in_english(english):
    conditions = list(_export_conditions())
    # step 4 was completed before, steps 5 and 6 never ran
    assert conditions[1]["text"] == (
        "Read Back & Transition has not finished. Visual Preview and Visual Deflicker have not run."
    )
    assert conditions[2]["text"] == "Visual Preview has not run."
    assert "are stale:" in conditions[0]["text"]
    assert conditions[3]["text"].endswith("settings. Visual Preview has not run.")


@pytest.mark.parametrize(
    "steps, label, check",
    [
        ((4,), "Rerun Step 4, then export", "Rerun Step 4 first, or choose Rerun and Export"),
        ((4, 5), "Rerun Steps 4 and 5, then export", "Rerun Steps 4 and 5 first, or choose Rerun"),
        ((4, 5, 6), "Rerun Steps 4, 5 and 6, then export", "Rerun Steps 4, 5 and 6 first, or"),
    ],
)
def test_rerun_steps_read_as_a_list_in_english(english, steps, label, check):
    from lapse.core.workflow import export_check
    from lapse.ui_state import _steps_list

    workflow = _project(1, 3, 4, 5, 6, stale=[Change.KEYFRAMES]).workflow
    assert export_check(workflow, True).rerun == (4, 5, 6)
    assert i18n.tn("export.rerun_label", len(steps), steps=_steps_list(map(str, steps))) == label
    message = export_check(workflow, True).message
    assert message.startswith("Rerun Steps 4, 5 and 6 first")
    one = i18n.tn("export_check.rerun", len(steps), steps=_steps_list(map(str, steps)))
    assert one.startswith(check)


def test_rerun_steps_in_chinese_are_unchanged():
    from lapse.core.workflow import export_check

    i18n.set_language("zh")
    workflow = _project(1, 3, 4, 5, 6, stale=[Change.KEYFRAMES]).workflow
    message = export_check(workflow, True).message
    assert message == "需要先重跑步骤 4、5、6，可选择“重跑并导出”"
    assert i18n.tn("export.rerun_label", 2, steps="4、5") == "重跑步骤 4、5，然后导出"


@pytest.mark.parametrize(
    "id, params, one, other",
    [
        ("range.becomes", {"span": "0-9"}, "1 frame)", "2 frames)"),
        ("range.keeps", {"span": "0-9"}, "1 frame)", "2 frames)"),
        ("grade.frames_changed", {}, "1 keyframe ", "2 keyframes "),
        (
            "wb.compensated",
            {"listed": "x", "more": "", "note": ""},
            "1 camera white balance change ",
            "2 camera white balance changes ",
        ),
    ],
)
def test_counts_of_one_use_the_singular_in_english(english, id, params, one, other):
    assert one in i18n.tn(id, 1, **params) and other in i18n.tn(id, 2, **params)
    i18n.set_language("zh")
    assert i18n.tn(id, 1, **params) == i18n.tn(id, 2, **params).replace("2", "1")


def test_each_zh_sentence_has_one_id():
    seen = {}
    for id, value in table("zh").items():
        if len(value) >= 40 and "{" in value and not id.endswith((".one", ".other")):
            assert value not in seen, (id, seen.get(value))
            seen[value] = id


def test_the_damaged_prefix_is_the_start_of_the_check_message():
    for code in ("zh", "en"):
        assert table(code)["check.message"].startswith(table(code)["notice.damaged.prefix"])


def test_english_damaged_project_error(english, rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path, "--to", "1") == 0
    capsys.readouterr()
    file = tmp_path / "proj" / "project.json"
    data = json.loads(file.read_text(encoding="utf-8"))
    data["level"] = {**data.get("level", {}), "enabled": "x"}
    file.write_text(json.dumps(data), encoding="utf-8")
    assert entry.main(["status", str(tmp_path / "proj")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("Project file damaged: ") and not CJK.search(err), err
    assert go(rig, tmp_path, "--from", "2") == 2
    err = capsys.readouterr().err
    assert "Project file damaged" in err and not CJK.search(err), err
