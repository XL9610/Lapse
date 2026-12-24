"""LC-AC17: the camera white balance warning of `lapse run` and MCP `status` (LC-R14), with the
stand-in CLI and decoder of `test_run`."""

import copy
import json

import pytest
import test_run
from mcp import Client
from test_mcp import bench, call, complete_run, drive  # noqa: F401
from test_run import RECORDED, relative
from test_run import rig as _rig  # noqa: F401

from lapse.headless import WB_UNRECORDED

# The subject here is the relative white balance scale (LC-R14), where the fixed camera profile
# cannot be used (LC-R17 item 7): the stand-in reads back a relative scale and the runs switch the
# profile off.
BASE = relative(RECORDED)


@pytest.fixture
def rig(_rig):  # noqa: F811
    _rig.default_grading = BASE
    return _rig


def go(stand_in, tmp_path, *extra, **kwargs):
    return test_run.go(stand_in, tmp_path, "--no-fixed-look", *extra, **kwargs)


CLIP = "4,30"
JUMP_AT = 20
LINE = "相机白平衡在剪辑范围内变了"


def jumpy(stand_in, at, step=None):
    """A decoder whose white balance changes by 0.1 in log2(R/B) from frame ``at`` on (and back
    every ``step`` frames when given)."""
    plain = stand_in.decoder

    def decoder(path):
        image, wb = plain(path)
        index = int(path.stem[3:])
        up = index >= at if step is None else (index // step) % 2 == 1
        return image, [wb[0] * 2**0.1 if up else wb[0], *wb[1:]]

    stand_in.decoder = decoder


def prepare(stand_in, tmp_path, kelvin=False):
    """Step 1 and 2 done, every key frame in the library; the read-back is relative unless
    ``kelvin``, when it is the real 0.23.0 recording (`scale: kelvin`): LC-R14 checks nothing."""
    assert go(stand_in, tmp_path, "--range", CLIP, "--to", "2") == 0
    names = sorted(json.loads((tmp_path / "proj" / "project.json").read_text("utf-8"))["keyframes"])
    stand_in.catalog = {name: 11 + i for i, name in enumerate(names)}
    if kelvin:
        stand_in.gradings = {11 + i: copy.deepcopy(RECORDED) for i in range(len(names))}


def summary_of(capsys):
    return json.loads(capsys.readouterr().out.splitlines()[-1])


def test_relative_read_back_and_a_change_print_the_line(rig, tmp_path, capsys):  # noqa: F811
    jumpy(rig, JUMP_AT)
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "4") == 0
    out = capsys.readouterr().out
    lines = [x for x in out.splitlines() if x.startswith(LINE)]
    assert lines == [
        f"{LINE} 1 处（第 {JUMP_AT} 帧 DSC{JUMP_AT:04d}.ARW），成片在这些位置可能跳色。"
        "LightCraft 对这台相机用的是相对白平衡；拍摄时把白平衡固定可以避免。"
    ]
    assert out.index("步骤 4/7 读回并过渡: 完成") < out.index(LINE)
    jumps = rig.result.wb_jumps
    assert [(j["frame"], j["file"]) for j in jumps] == [(JUMP_AT, f"DSC{JUMP_AT:04d}.ARW")]
    assert jumps[0]["delta"] == pytest.approx(0.1)

    assert go(rig, tmp_path, "--from", "3", "--to", "4", "--json") == 0
    assert summary_of(capsys)["wb_jumps"] == jumps


def test_the_0_23_0_recording_is_kelvin_and_checks_nothing(rig, tmp_path, capsys):  # noqa: F811
    jumpy(rig, JUMP_AT)
    prepare(rig, tmp_path, kelvin=True)
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "4") == 0
    out = capsys.readouterr().out
    assert LINE not in out and WB_UNRECORDED not in out
    assert go(rig, tmp_path, "--from", "3", "--to", "4", "--json") == 0
    assert summary_of(capsys)["wb_jumps"] is None


def test_no_change_gives_an_empty_list_and_no_line(rig, tmp_path, capsys):  # noqa: F811
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "4") == 0
    assert LINE not in capsys.readouterr().out
    assert rig.result.wb_jumps == []
    assert go(rig, tmp_path, "--from", "3", "--to", "4", "--json") == 0
    assert summary_of(capsys)["wb_jumps"] == []


def test_a_run_that_stops_before_the_read_back_has_null(rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path, "--range", CLIP, "--to", "2", "--json") == 0
    assert summary_of(capsys)["wb_jumps"] is None


def test_a_deleted_record_is_said_and_remeter_restores_the_report(rig, tmp_path, capsys):  # noqa: F811
    jumpy(rig, JUMP_AT)
    prepare(rig, tmp_path)
    (tmp_path / "proj" / "cache" / "camera_wb.npy").unlink()
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "4") == 0
    out = capsys.readouterr().out
    assert WB_UNRECORDED in out.splitlines() and LINE not in out
    assert rig.result.wb_jumps is None
    assert not (tmp_path / "proj" / "cache" / "camera_wb.npy").exists()

    assert go(rig, tmp_path, "--remeter", "--to", "4") == 0
    out = capsys.readouterr().out
    assert WB_UNRECORDED not in out and f"第 {JUMP_AT} 帧" in out
    assert [j["frame"] for j in rig.result.wb_jumps] == [JUMP_AT]


def test_more_than_five_changes_list_five_and_the_total(rig, tmp_path, capsys):  # noqa: F811
    jumpy(rig, 0, step=4)  # the white balance flips every 4 frames: 6 changes in 4..30
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "4") == 0
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith(LINE))
    assert f"变了 {len(rig.result.wb_jumps)} 处" in line
    assert len(rig.result.wb_jumps) == 6
    assert line.count("第 ") == 5 and "第 28 帧" not in line and "第 24 帧" in line


def test_the_parameters_and_frames_csv_do_not_depend_on_the_jumps(rig, tmp_path):  # noqa: F811
    plain_decoder = rig.decoder
    built = {}
    for name in ("plain", "jump"):
        folder = tmp_path / name
        folder.mkdir()
        rig.decoder = plain_decoder
        if name == "jump":
            jumpy(rig, JUMP_AT)
        prepare(rig, folder)
        assert go(rig, folder, "--from", "3", "--to", "5") == 0
        assert bool(rig.result.wb_jumps) == (name == "jump")
        built[name] = folder / "proj"
    plain, jump = built["plain"], built["jump"]
    files = sorted(p.relative_to(plain) for p in (plain / "settings").rglob("*") if p.is_file())
    assert files
    assert files == sorted(
        p.relative_to(jump) for p in (jump / "settings").rglob("*") if p.is_file()
    )
    for rel in [*files, "cache/frames.csv", "frames.csv"]:
        assert (plain / rel).read_bytes() == (jump / rel).read_bytes()


def test_mcp_status_carries_the_same_list(bench):  # noqa: F811
    async def scenario():
        params = bench.params()
        params.env["RIG_WB_JUMP"] = str(JUMP_AT)
        async with Client(params) as client:
            status = await complete_run(client, bench, range=[4, 30], fixed_look=False)
            jumps = status["wb_jumps"]
            assert [(j["frame"], j["file"]) for j in jumps] == [(JUMP_AT, f"DSC{JUMP_AT:04d}.ARW")]
            assert jumps[0]["delta"] == pytest.approx(0.1)
            assert status["outcome"]["summary"]["wb_jumps"] == jumps
            again = (await call(client, "status", project=str(bench.project))).structured_content
            assert again["wb_jumps"] == jumps

    drive(scenario())


def test_the_line_waits_for_step_4_and_a_run_to_step_3_prints_none(rig, tmp_path, capsys):  # noqa: F811
    jumpy(rig, JUMP_AT)
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 0
    assert LINE not in capsys.readouterr().out


def test_a_record_with_one_recorded_frame_in_range_is_not_unrecorded(rig, tmp_path, capsys):  # noqa: F811
    prepare(rig, tmp_path)
    assert go(rig, tmp_path, "--range", "4,4", "--from", "1", "--to", "1") == 0
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "4") == 0
    assert WB_UNRECORDED not in capsys.readouterr().out
    assert rig.result.wb_jumps == []


def test_a_fresh_project_with_no_graded_key_frame_reports_the_jumps(rig, tmp_path, capsys):  # noqa: F811
    """The key frames take the camera default; its relative scale is what is checked."""
    jumpy(rig, JUMP_AT)
    assert go(rig, tmp_path, "--range", CLIP, "--to", "2") == 0
    capsys.readouterr()
    assert rig.catalog == {}
    assert go(rig, tmp_path, "--from", "3", "--to", "4") == 0
    out = capsys.readouterr().out
    assert "图库中有 0 个关键帧" in out
    assert f"第 {JUMP_AT} 帧 DSC{JUMP_AT:04d}.ARW" in out
    assert [j["frame"] for j in rig.result.wb_jumps] == [JUMP_AT]


def test_a_kelvin_camera_default_with_no_graded_key_frame_checks_nothing(rig, tmp_path, capsys):  # noqa: F811
    jumpy(rig, JUMP_AT)
    # 7 is the id the stand-in gives the camera-default import
    rig.gradings = {7: copy.deepcopy(RECORDED)}
    assert go(rig, tmp_path, "--range", CLIP, "--to", "2") == 0
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "3", "--to", "4") == 0
    out = capsys.readouterr().out
    assert LINE not in out and WB_UNRECORDED not in out
    assert rig.result.wb_jumps is None
