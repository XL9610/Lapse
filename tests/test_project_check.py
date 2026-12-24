"""PRJ-R11, PRJ-AC15: invalid values in project.json are refused on read and can be repaired."""

import asyncio
import copy
import json
import os
import sys

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

import lapse.__main__ as entry
from lapse import guard
from lapse import project as store
from lapse.core.project import Project
from lapse.core.project_check import InvalidItem, check_data
from lapse.core.workflow import Change, Status
from lapse.lock import LOCK_FILE, ProjectLocked
from lapse.project import (
    DAMAGED_FILE,
    PROJECT_FILE,
    ProjectDamaged,
    RepairResult,
    check_project,
    read_project,
    repair_project,
)

FRAMES = [f"DSC{i:04d}.ARW" for i in range(10)]


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


class Bench:
    def __init__(self, tmp_path):
        self.footage = tmp_path / "footage"
        self.footage.mkdir()
        for name in FRAMES:
            (self.footage / name).write_bytes(b"raw " + name.encode())
        self.project = tmp_path / "proj"
        store.create(self.project, self.footage)
        guard.reset()
        self.output = tmp_path / "out.mp4"

    @property
    def path(self):
        return self.project / PROJECT_FILE

    def data(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def write(self, data=None, *, text=None):
        self.path.write_text(text or json.dumps(data, ensure_ascii=False, indent=2), "utf-8")

    def edit(self, **changes):
        """Set dotted paths (`export.fps`) in the stored JSON."""
        data = self.data()
        for key, value in changes.items():
            *parents, last = key.split(".")
            node = data
            for part in parents:
                node = node[part]
            node[last] = value
        self.write(data)

    def frames(self, names=FRAMES, done=True):
        (self.project / "cache").mkdir(exist_ok=True)
        text = "file,x\n" + "".join(f"{name},1\n" for name in names)
        (self.project / "cache" / "frames.csv").write_text(text, encoding="utf-8")
        if done:
            data = self.data()
            data["workflow"]["steps"]["1"]["status"] = "DONE"
            self.write(data)

    def snapshot(self):
        return {
            str(p.relative_to(root)): p.read_bytes()
            for root in (self.project, self.footage)
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }

    def run(self, *extra):
        return entry.main(
            ["run", str(self.footage), "--project", str(self.project), "-o", str(self.output)]
            + list(extra)
        )

    def status(self, *extra):
        return entry.main(["status", str(self.project), *extra])

    def repair(self):
        return entry.main(["repair", str(self.footage), "--project", str(self.project)])


@pytest.fixture
def bench(tmp_path):
    return Bench(tmp_path)


KEYFRAME = {"p": [1, 2]}
DUP_TEXT = '{"DSC0001.ARW": {"p": [1]}, "DSC0001.ARW": {"p": [2]}}'

# (id, edits, with frames.csv, expected key, text in the message)
CASES = [
    ("fps", {"export.fps": 0}, False, "export.fps", "导出帧率是 0"),
    ("size1", {"export.size": [1, 1]}, False, "export.size", "导出尺寸是 [1,1]"),
    (
        "size2",
        {"export.size": {"$tuple": [5, 5]}},
        False,
        "export.size",
        "导出尺寸是 [5,5]",
    ),
    ("crf-str", {"export.crf": "18"}, False, "export.crf", '导出 CRF是 "18"'),
    ("crf-99", {"export.crf": 99}, False, "export.crf", "导出 CRF是 99"),
    ("engine", {"export.engine": "x"}, False, "export.engine", '导出引擎是 "x"'),
    ("aspect", {"export.aspect": "4:3"}, False, "export.aspect", '导出画幅是 "4:3"'),
    ("crop", {"export.crop_position": 2}, False, "export.crop_position", "导出裁切位置是 2"),
    ("apply", {"export.apply_deflicker": 1}, False, "export.apply_deflicker", "导出去闪开关是 1"),
    ("strength", {"level.strength": 150}, False, "level.strength", "level 强度是 150"),
    ("enabled", {"level.enabled": "yes"}, False, "level.enabled", 'level 开关是 "yes"'),
    ("radius", {"deflicker.radius": -1}, False, "deflicker.radius", "去闪窗口半径是 -1"),
    ("dstrength", {"deflicker.strength": -5}, False, "deflicker.strength", "去闪强度是 -5"),
    ("threshold", {"deflicker.threshold": "a"}, False, "deflicker.threshold", '去闪阈值是 "a"'),
    ("clip-order", {"clip_range": [5, 2]}, False, "clip_range", "剪辑范围是 [5,2]"),
    ("clip-end", {"clip_range": [0, 10]}, True, "clip_range", "剪辑范围是 [0,10]"),
    (
        "unknown-key",
        {"keyframes": {"NOPE.ARW": KEYFRAME}},
        True,
        "keyframes.NOPE.ARW",
        '关键帧 "NOPE.ARW"是',
    ),
    ("region-order", {"region": [0.5, 0, 0.2, 1]}, False, "region", "参考区域是 [0.5,0,0.2,1]"),
    ("region-range", {"region": [0, 0, 2, 1]}, False, "region", "参考区域是 [0,0,2,1]"),
    ("section", {"export": "x"}, False, "export", '导出设置是 "x"'),
    ("keyframes", {"keyframes": []}, False, "keyframes", "关键帧是 []"),
    ("kf-value", {"keyframes": {"A.ARW": 3}}, False, "keyframes.A.ARW", '关键帧 "A.ARW"是 3'),
]


def damaged(bench, edits, frames):
    if frames:
        bench.frames()
    bench.edit(**edits)


@pytest.mark.parametrize(
    ("edits", "frames", "key", "text"), [c[1:] for c in CASES], ids=[c[0] for c in CASES]
)
def test_each_invalid_value_is_listed_and_refused(bench, capsys, edits, frames, key, text):
    damaged(bench, edits, frames)
    items = check_project(bench.project)
    assert [item.key for item in items] == [key]
    assert text in items[0].message and items[0].message.startswith("项目文件损坏：")
    before = bench.snapshot()
    assert bench.run() == 2
    err = capsys.readouterr().err
    assert items[0].message in err
    assert bench.snapshot() == before
    assert bench.status() == 2
    assert items[0].message in capsys.readouterr().err
    assert bench.snapshot() == before
    with pytest.raises(ProjectDamaged):
        read_project(bench.project)


def test_duplicate_keyframe_name_in_the_json_text(bench):
    text = bench.path.read_text(encoding="utf-8").replace(
        '"keyframes": {}', '"keyframes": ' + DUP_TEXT
    )
    bench.write(text=text)
    items = check_project(bench.project)
    assert [item.key for item in items] == ["keyframes.DSC0001.ARW"]
    assert "不止一次" in items[0].reason


def test_keyframe_names_with_one_key_are_a_duplicate(bench, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", True)
    bench.edit(keyframes={"a.ARW": KEYFRAME, "A.arw": KEYFRAME})
    assert [i.key for i in check_project(bench.project)] == ["keyframes.A.arw"]


def test_two_items_are_both_listed(bench, capsys):
    bench.edit(**{"export.fps": 0, "clip_range": [5, 2]})
    lines = [i.message for i in check_project(bench.project)]
    assert len(lines) == 2
    assert bench.run() == 2
    assert capsys.readouterr().err.splitlines()[:-1] == lines  # then how to repair them
    assert bench.status() == 2
    assert capsys.readouterr().err.splitlines() == lines


def test_run_json_error_event(bench, capsys):
    bench.edit(**{"export.fps": 0})
    assert bench.run("--json") == 2
    event = json.loads(capsys.readouterr().out)
    assert event["event"] == "error" and event["code"] == "project_damaged"
    assert "导出帧率是 0" in event["message"]


def test_status_json_lists_the_items(bench, capsys):
    bench.edit(**{"export.fps": 0, "clip_range": [5, 2]})
    before = bench.snapshot()
    assert bench.status("--json") == 2
    out = json.loads(capsys.readouterr().out)
    assert out["damaged"] is True
    assert [i["message"] for i in out["items"]] == [i.message for i in check_project(bench.project)]
    assert bench.snapshot() == before


def test_healthy_status_is_unchanged(bench, capsys):
    assert bench.status() == 0
    assert "步骤 1/7" in capsys.readouterr().out


def test_frame_dependent_checks_need_step_one_done(bench):
    bench.edit(clip_range=[0, 9999], keyframes={"NOPE.ARW": KEYFRAME})
    assert check_project(bench.project) == []
    bench.edit(clip_range=[5, 2])
    assert [i.key for i in check_project(bench.project)] == ["clip_range"]
    bench.edit(clip_range=[0, 9999])
    bench.frames(done=False)
    assert check_project(bench.project) == []


def test_done_with_missing_or_half_written_frames_csv(bench):
    bench.edit(clip_range=[0, 9999])
    data = bench.data()
    data["workflow"]["steps"]["1"]["status"] = "DONE"
    bench.write(data)
    assert check_project(bench.project) == []
    (bench.project / "cache").mkdir()
    for text in ("", "file,x\n", "fi", "file,x\nDSC0000.ARW,1\nDSC00"):
        (bench.project / "cache" / "frames.csv").write_text(text, encoding="utf-8")
        assert [i.key for i in check_project(bench.project)] in ([], ["clip_range"])
    (bench.project / "cache" / "frames.csv").write_bytes(b"\xff\xfe\x00")
    assert check_project(bench.project) == []


def test_check_data_never_raises_for_wrong_types():
    data = {"export": 5, "level": [], "deflicker": None, "clip_range": "x", "keyframes": 1}
    data |= {"region": {"a": 1}}
    keys = [i.key for i in check_data(data)]
    assert keys == ["export", "level", "deflicker", "clip_range", "keyframes", "region"]
    assert check_data({}) == []


def test_value_text_is_cut():
    item = check_data({"export": {"fps": "x" * 100}})[0]
    assert len(item.value_text) == 61 and item.value_text.endswith("…")


@pytest.mark.parametrize("version", [2, 0, None])
def test_an_unknown_schema_is_refused_with_a_message_and_not_repaired(bench, capsys, version):
    bench.edit(schema_version=version)
    before = bench.snapshot()
    with pytest.raises(ValueError) as error:
        read_project(bench.project)
    assert not isinstance(error.value, ProjectDamaged)
    for refused in (bench.run, bench.status, bench.repair):
        assert refused() == 2
        assert "schema" in capsys.readouterr().err
    assert bench.snapshot() == before


@pytest.mark.parametrize("damage", [b"", bytes(900), b'{"schema_ver', b"\xff\xfe\x00", b"[]"])
def test_an_unreadable_file_is_refused_set_aside_and_the_project_starts_new(bench, capsys, damage):
    """PRJ-AC15: what a power cut leaves of project.json is no traceback and no dead end."""
    bench.frames()
    bench.path.write_bytes(damage)
    before = bench.snapshot()
    (item,) = check_project(bench.project)
    for refused in (bench.run, lambda: bench.run("--from", "7"), bench.status):
        assert refused() == 2
        assert item.message in capsys.readouterr().err
    assert bench.run("--json") == 2
    event = json.loads(capsys.readouterr().out)
    assert event["code"] == "project_damaged"
    command = f'lapse repair "{bench.footage}" --project "{bench.project}"'
    assert event["message"].splitlines()[-1] == f"修复：{command}"
    assert bench.snapshot() == before
    assert bench.repair() == 0
    assert DAMAGED_FILE in capsys.readouterr().out
    after = bench.snapshot()
    assert after.pop(DAMAGED_FILE) == damage
    assert after.keys() == before.keys()
    assert all(after[name] == before[name] for name in before if name != PROJECT_FILE)
    assert read_project(bench.project) == Project(footage=bench.footage.resolve())
    assert bench.repair() == 0
    assert "项目文件没有问题" in capsys.readouterr().out


def test_run_ends_a_refusal_with_the_repair_command(bench, capsys):
    bench.edit(**{"export.fps": 0})
    assert bench.run() == 2
    assert capsys.readouterr().err.splitlines()[-1].startswith("修复：lapse repair ")


def test_damaged_carries_items_and_a_safe_project(bench):
    bench.edit(**{"export.fps": 0, "region": [0, 0, 2, 1]})
    with pytest.raises(ProjectDamaged) as error:
        read_project(bench.project)
    damage = error.value
    assert [i.key for i in damage.items] == ["export.fps", "region"]
    assert isinstance(damage.items[0], InvalidItem)
    assert damage.project_dir == bench.project
    assert damage.project.footage == bench.footage.resolve()
    assert damage.project.export.fps == 30 and damage.project.region is None
    assert str(damage) == "\n".join(i.message for i in damage.items)


def test_repair_keeps_everything_else(bench, capsys):
    bench.frames()
    bench.edit(
        **{
            "export.fps": 0,
            "clip_range": [0, 99],
            "range_chosen": True,
            "region": [0, 0, 2, 1],
            "keyframes": {
                "DSC0001.ARW": {"a": 1},
                "NOPE.ARW": KEYFRAME,
                "DSC0002.ARW": {"a": 2},
            },
        }
    )
    (bench.project / "lightcraft-library").mkdir()
    (bench.project / "lightcraft-library" / "x.bin").write_bytes(b"x")
    original = bench.path.read_bytes()
    before = bench.snapshot()
    old = bench.data()
    assert bench.repair() == 0
    out = capsys.readouterr().out
    assert out.count("→") == 4 and "原文件已另存为 " in out and "去掉" in out
    after = bench.snapshot()
    assert after.pop(DAMAGED_FILE) == original
    for name, content in before.items():
        if name != PROJECT_FILE:
            assert after[name] == content
    assert set(after) == set(before)
    new = bench.data()
    assert new["export"]["fps"] == 30
    assert new["clip_range"] == {"$tuple": [0, 9]} and new["range_chosen"] is False
    assert new["region"] is None
    assert list(new["keyframes"]) == ["DSC0001.ARW", "DSC0002.ARW"]
    for data in (old, new):
        for key in ("export", "region", "clip_range", "range_chosen", "keyframes"):
            data.pop(key)
        data["workflow"].pop("inputs")
    assert new == old
    assert check_project(bench.project) == []
    snap = bench.snapshot()
    assert bench.repair() == 0
    assert "项目文件没有问题" in capsys.readouterr().out
    assert bench.snapshot() == snap
    assert bench.run("--from", "2") != 2 or "损坏" not in capsys.readouterr().err


def test_repair_without_frame_list_clears_the_range(bench):
    bench.edit(clip_range=[5, 2], range_chosen=True)
    result = repair_project(bench.project)
    assert [i.key for i in result.changed] == ["clip_range"]
    stored = read_project(bench.project)
    assert stored.clip_range is None and stored.range_chosen is False


def test_repair_overwrites_an_old_damaged_file_and_keeps_the_first_duplicate(bench):
    bench.frames()
    (bench.project / DAMAGED_FILE).write_text("old", encoding="utf-8")
    text = bench.path.read_text(encoding="utf-8").replace(
        '"keyframes": {}',
        '"keyframes": {"DSC0001.ARW": {"p": [1]}, "DSC0003.ARW": {"q": 1}, '
        '"DSC0001.ARW": {"p": [2]}}',
    )
    bench.write(text=text)
    original = bench.path.read_bytes()
    result = repair_project(bench.project)
    assert (bench.project / DAMAGED_FILE).read_bytes() == original
    assert result.damaged_path == bench.project / DAMAGED_FILE
    assert read_project(bench.project).keyframes == {
        "DSC0001.ARW": {"p": [1]},
        "DSC0003.ARW": {"q": 1},
    }


def test_repair_on_a_healthy_project_writes_nothing(bench, capsys):
    before = bench.snapshot()
    assert bench.repair() == 0
    assert "项目文件没有问题" in capsys.readouterr().out
    assert bench.snapshot() == before
    assert repair_project(bench.project) == RepairResult([], None)
    assert bench.snapshot() == before


def test_repair_refused_while_another_process_holds_the_lock(bench, capsys):
    bench.edit(**{"export.fps": 0})
    (bench.project / LOCK_FILE).write_text(json.dumps({"pid": os.getpid(), "opener": "ui"}))
    before = bench.snapshot()
    assert bench.repair() == 2
    assert "ui" in capsys.readouterr().err
    assert bench.snapshot() == before
    with pytest.raises(ProjectLocked):
        repair_project(bench.project)
    assert bench.snapshot() == before


def test_repair_items_match_and_workflow_follows_wf_r2(bench):
    project = read_project(bench.project)
    for step in range(1, 7):
        project.workflow.complete(step)
    project.workflow.set_input(Change.REGION, None)
    guard.init([bench.footage])
    store.save(bench.project, project)
    guard.reset()
    bench.edit(region=[0, 0, 2, 1])
    result = repair_project(bench.project)
    (item,) = result.changed
    assert (item.key, item.name, item.old, item.new) == ("region", "参考区域", [0, 0, 2, 1], None)
    assert item.text == "参考区域：[0,0,2,1] → null"
    after = read_project(bench.project)
    assert all(after.workflow.status(s) is Status.DONE for s in range(1, 7))
    assert after.workflow.inputs[Change.REGION] is None


def test_repaired_clip_range_makes_later_steps_stale(bench):
    bench.frames()
    project = read_project(bench.project)
    for step in range(1, 7):
        project.workflow.complete(step)
    project.clip_range = (2, 5)
    project.workflow.set_input(Change.CLIP_RANGE, (2, 5))
    guard.init([bench.footage])
    store.save(bench.project, project)
    guard.reset()
    bench.edit(clip_range=[0, 99])
    repair_project(bench.project)
    after = read_project(bench.project)
    assert after.clip_range == (0, 9)
    assert [after.workflow.is_stale(s) for s in range(1, 7)] == [False] * 3 + [True] * 3
    assert all(after.workflow.status(s) is Status.DONE for s in range(1, 7))


def test_mcp_run_status_scores_and_frame_refuse(bench, tmp_path):
    bench.edit(**{"export.fps": 0})
    before = bench.snapshot()
    home = tmp_path / "home"
    home.mkdir()
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", "from lapse.mcp_server import serve; serve()"],
        env={"HOME": str(home), "USERPROFILE": str(home), "PYTHONUTF8": "1"},
    )

    async def scenario():
        async with Client(params) as client:
            calls = {
                "run": {"footage": str(bench.footage), "project": str(bench.project)}
                | {"output": str(bench.output)},
                "status": {"project": str(bench.project)},
                "scores": {"project": str(bench.project)},
                "frame": {"project": str(bench.project), "index": 0, "stage": "final"},
            }
            for name, arguments in calls.items():
                result = await client.call_tool(name, arguments)
                assert result.is_error, name
                assert "project_damaged" in result.content[0].text, name
                assert "导出帧率是 0" in result.content[0].text, name

    asyncio.run(asyncio.wait_for(scenario(), 120))
    assert bench.snapshot() == before


def test_changed_input_shape_matches_the_writers(bench):
    bench.edit(**{"export.fps": 0, "level.strength": 500, "deflicker.radius": -1})
    repair_project(bench.project)
    inputs = read_project(bench.project).workflow.inputs
    assert inputs[Change.EXPORT_SETTINGS] == (
        (1920, 1080),
        30,
        18,
        False,
        "lightcraft",
        None,
        "auto",
        0.5,
    )
    assert inputs[Change.LEVEL] == (True, 100.0)
    assert inputs[Change.DEFLICKER_PARAMS] == (0.04, 7, 100.0)
    assert copy.deepcopy(inputs[Change.CLIP_RANGE]) is None


def test_a_frames_file_shorter_than_the_photos_is_not_trusted(bench):
    bench.frames(FRAMES[:4])
    bench.edit(clip_range=[0, 9], keyframes={"NOPE.ARW": KEYFRAME})
    assert check_project(bench.project) == []
