"""PRJ-R1 and PRJ-R5: a photo folder's project data is only its `.lapse`; an old `project.json` in
the photo folder itself is never read, changed or deleted."""

import json

import pytest
from test_mcp import Bench as McpBench
from test_mcp import (  # noqa: F401  (the fixtures and helpers of the MCP tests)
    Client,
    _reset_guard,
    call,
    drive,
    refusal,
)
from test_run import rig as _rig  # noqa: F401

import lapse.__main__ as entry
from lapse.core.project import Project, to_dict
from lapse.core.workflow import Status
from lapse.headless import (
    ROOT_FILE_CLI,
    ROOT_FILE_MCP,
    BadArgs,
    find_project,
    resolve_project,
)
from lapse.project import default_dir, is_photo_folder
from lapse.ui_session import Session
from tests.test_load_folder import Rig as LoadRig
from tests.test_load_folder import make_folder


def project_text(footage, steps, clip, keyframes=(), with_footage=False):
    project = Project(footage=footage, clip_range=clip)
    for step in steps:
        project.workflow.complete(step)
    for frame in keyframes:
        project.keyframes[str(frame)] = {}
    return json.dumps(to_dict(project, with_footage=with_footage), ensure_ascii=False)


def old_root(folder, steps=(1,), clip=(1, 3)):
    """An old root `project.json` that marks step 1 done and a clip range of its own."""
    path = folder / "project.json"
    path.write_text(project_text(folder, steps, clip, with_footage=True), encoding="utf-8")
    return path


def lapse_data(folder, steps=(1, 2), clip=(2, 5)):
    data = folder / ".lapse"
    data.mkdir()
    (data / "project.json").write_text(project_text(folder, steps, clip), encoding="utf-8")
    return data


def stamp(path):
    return path.read_bytes(), path.stat().st_mtime_ns


def status_json(folder, capsys):
    capsys.readouterr()
    assert entry.main(["status", str(folder), "--json"]) == 0
    return json.loads(capsys.readouterr().out)


@pytest.fixture
def photos(tmp_path):
    folder = tmp_path / "photos"
    folder.mkdir()
    for i in range(3):
        (folder / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    return folder


@pytest.fixture
def rig(_rig):  # noqa: F811
    return _rig


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))


def test_is_photo_folder(tmp_path, photos):
    (photos / "project.json").write_text("{}", encoding="utf-8")
    assert is_photo_folder(photos)
    lower = tmp_path / "lower"
    lower.mkdir()
    (lower / "a.arw").write_bytes(b"")
    assert is_photo_folder(lower)
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "project.json").write_text("{}", encoding="utf-8")
    assert not is_photo_folder(empty)
    assert not is_photo_folder(tmp_path / "missing")
    assert not is_photo_folder(photos / "DSC0000.ARW")


def test_both_files_find_project_and_status_read_the_dot_lapse(photos, capsys):
    root = old_root(photos)
    data = lapse_data(photos)
    before = stamp(root)
    assert find_project(photos) == data.resolve()
    capsys.readouterr()
    assert entry.main(["status", str(photos)]) == 0
    text = capsys.readouterr().out
    assert "步骤 2/7" in text and "已完成" in text
    result = status_json(photos, capsys)
    assert result["clip_range"] == [2, 5]
    assert [s["state"] for s in result["steps"]][:2] == ["已完成", "已完成"]
    assert stamp(root) == before


def test_only_root_file_finds_nothing_and_status_exits_2(photos, capsys):
    root = old_root(photos)
    before = stamp(root)
    assert find_project(photos) is None
    capsys.readouterr()
    assert entry.main(["status", str(photos)]) == 2
    assert "project.json" in capsys.readouterr().err
    assert entry.main(["status", str(photos), "--json"]) == 2
    assert "project.json" in capsys.readouterr().err
    assert stamp(root) == before
    assert not (photos / ".lapse").exists()


def test_mcp_status_reads_the_dot_lapse_and_not_the_root_file(tmp_path):
    bench = McpBench(tmp_path)
    root = old_root(bench.footage)
    before = stamp(root)
    params = bench.params()
    params.env = {
        **params.env,
        "HOME": str(tmp_path / "home"),
        "USERPROFILE": str(tmp_path / "home"),
    }

    async def scenario():
        async with Client(params) as client:
            missing = await refusal(client, "status", project=str(bench.footage))
            lapse_data(bench.footage)
            found = (await call(client, "status", project=str(bench.footage))).structured_content
            return missing, found

    missing, found = drive(scenario())
    assert "not_found" in missing and ".lapse" in missing
    assert found["clip_range"] == [2, 5]
    assert stamp(root) == before


def test_load_folder_reads_the_dot_lapse_and_not_the_root_file(tmp_path):
    folder = make_folder(tmp_path, "both", 4)
    root = old_root(folder)
    data = lapse_data(folder, clip=(2, 3))
    before = stamp(root)
    loader = LoadRig(tmp_path)
    try:
        assert loader.session.load_folder(folder)
        assert loader.session.project_dir == data.resolve()
        assert loader.session.project.clip_range == (2, 3)
        assert loader.session.project.workflow.status(2) is Status.DONE
        loader.settle()
    finally:
        loader.session.close()
        loader.scheduler.shutdown()
    assert stamp(root) == before


def test_load_folder_with_only_the_root_file_is_a_new_folder(tmp_path):
    folder = make_folder(tmp_path, "root", 4)
    root = old_root(folder)
    before = stamp(root)
    loader = LoadRig(tmp_path)
    try:
        assert loader.session.load_folder(folder)
        assert loader.session.project.clip_range != (1, 3)
        assert loader.session.project.footage == folder.resolve()
        assert loader.session.project.workflow.status(2) is not Status.DONE
        loader.settle()
        assert stamp(root) == before
        assert (folder / ".lapse" / "project.json").is_file()
        assert stamp(root) == before
    finally:
        loader.session.close()
        loader.scheduler.shutdown()
    assert stamp(root) == before


def test_run_with_only_the_root_file_makes_a_new_dot_lapse(rig, tmp_path):
    rig.project_in_lapse = True
    root = old_root(rig.footage)
    before = stamp(root)
    assert entry.main(["run", str(rig.footage), "-o", str(tmp_path / "out.mp4"), "--to", "1"]) == 0
    assert stamp(root) == before
    own = rig.footage / ".lapse" / "project.json"
    assert own.is_file() and own.read_bytes() != before[0]
    assert find_project(rig.footage) == own.parent.resolve()
    root.unlink()  # the rig compares the folder with how it was before this test


def test_external_project_folder_and_a_direct_dot_lapse_open_as_before(photos, tmp_path, capsys):
    external = tmp_path / "external"
    external.mkdir()
    (external / "project.json").write_text(
        project_text(photos, (1,), (1, 4), with_footage=True), encoding="utf-8"
    )
    assert find_project(external) == external.resolve()
    assert status_json(external, capsys)["clip_range"] == [1, 4]
    data = lapse_data(photos)
    assert find_project(data) == data.resolve()
    assert status_json(data, capsys)["clip_range"] == [2, 5]


def test_folder_without_arw_and_with_a_root_file_is_its_own_project(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "project.json").write_text("{}", encoding="utf-8")
    assert find_project(folder) == folder.resolve()


def test_resolve_project_rules_are_unchanged(photos):
    old_root(photos)
    assert resolve_project(photos, None) == default_dir(photos.resolve())
    for project in (photos, photos / "sub"):
        with pytest.raises(BadArgs):
            resolve_project(photos, project)


def test_open_dir_of_an_external_project_gives_a_plain_notice(photos, tmp_path):
    external = tmp_path / "external"
    external.mkdir()
    (external / "project.json").write_text(
        project_text(photos, (1,), (1, 4), with_footage=True), encoding="utf-8"
    )
    session = Session(tmp_path / "recent.json")
    try:
        assert not session.open_dir(external)
        assert session.notice["title"] == "没有载入"
        assert "--project" not in session.notice["text"]
        assert session.project_dir is None
    finally:
        session.close()


def test_only_root_file_status_says_why_and_leaves_the_file(photos, capsys):
    root = old_root(photos)
    before = stamp(root)
    for extra in ([], ["--json"]):
        capsys.readouterr()
        assert entry.main(["status", str(photos), *extra]) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        assert ROOT_FILE_CLI in captured.err
        assert "--project" in captured.err
        assert "没有找到 project.json" not in captured.err
    assert stamp(root) == before
    assert not (photos / ".lapse").exists()


def test_status_without_any_project_json_keeps_the_old_line(photos, tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    for folder in (photos, empty, tmp_path / "missing"):
        for extra in ([], ["--json"]):
            capsys.readouterr()
            assert entry.main(["status", str(folder), *extra]) == 2
            captured = capsys.readouterr()
            assert captured.out == ""
            assert "没有找到 project.json：" in captured.err
            assert "只认它里面的 .lapse" not in captured.err


def test_mcp_status_on_only_a_root_file_says_why_and_without_it_says_missing(tmp_path):
    bench = McpBench(tmp_path)
    root = old_root(bench.footage)
    before = stamp(root)
    params = bench.params()
    params.env = {
        **params.env,
        "HOME": str(tmp_path / "home"),
        "USERPROFILE": str(tmp_path / "home"),
    }
    nothing = tmp_path / "nothing"
    nothing.mkdir()
    (nothing / "DSC0000.ARW").write_bytes(b"raw")

    async def scenario():
        async with Client(params) as client:
            only_root = await refusal(client, "status", project=str(bench.footage))
            none = await refusal(client, "status", project=str(nothing))
            return only_root, none

    only_root, none = drive(scenario())
    assert "not_found" in only_root and ROOT_FILE_MCP in only_root
    assert "--project" not in only_root and "project 参数" in only_root
    assert "not_found" in none and "不存在" in none and "只认它里面的 .lapse" not in none
    assert stamp(root) == before
