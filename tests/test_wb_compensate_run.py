"""LC-AC20 and LC-AC24: the compensation of LC-R15 (on by default, `lapse run --no-wb-compensate`
turns it off) with the stand-in CLI, decoder and render of `test_run`. The stand-in render makes
a flat-ish picture whose colour is a fixed response to the white balance in the settings plus the
shift the camera multipliers of that frame cause."""

import copy
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from mcp import Client
from PIL import Image
from test_mcp import bench, call, complete_run, drive, finished, held  # noqa: F401
from test_run import BASE, go, listing, rig  # noqa: F401
from test_wb_jumps_run import prepare, summary_of

from lapse import wb_compensate
from lapse.core import wb_compensation as wbc
from lapse.project import open_project

LINE = "相机白平衡在剪辑范围内变了"
FIRST, SECOND = 12, 22  # the frames after which the camera multipliers differ
CHANGES = {FIRST: 0.137, SECOND: 0.02}


def camera(index, changes=CHANGES):
    """The cumulative change of log2(R/B) of the camera multipliers at frame ``index``."""
    return sum(c for at, c in changes.items() if index >= at)


def _response_matrix():
    """The fixed linear response of the stand-in: (rg, bg) of a neutral grey as a linear map of the
    log of the white's cone responses, the derivative of `wbc.grey_response` at 6500 K / tint 0."""
    to_rgb = wbc._XYZ_TO_REC2020 @ wbc._BRADFORD_INVERSE
    grey = wbc._BRADFORD @ (wbc._REC2020_TO_XYZ @ np.ones(3))
    rgb = to_rgb @ grey
    d_log_rgb = to_rgb * grey[None, :] / rgb[:, None]  # d log(rgb) / d log(cone ratio)
    rows = np.array([[1, -1, 0], [0, -1, 1]])
    return rows @ d_log_rgb / np.log(2)


RESPONSE = _response_matrix()


def colour(index, temp, tint, changes=CHANGES, nonlinear=False):
    """The (rg, bg) of the stand-in render: the camera's shift and the white balance's response,
    linear in the log of the cone responses of the white (so a ratio of cone responses adds), or
    with ``nonlinear`` the response of a neutral grey (`wbc.grey_response`, not multiplicative)."""
    if nonlinear:
        drg, dbg = wbc.grey_response(temp, tint)
    else:
        drg, dbg = RESPONSE @ (np.log(wbc.cone(6500.0, 0.0)) - np.log(wbc.cone(temp, tint)))
    return 1.8 * camera(index, changes) + drg, -0.5 * camera(index, changes) + dbg


def with_camera(stand_in, changes=CHANGES):
    plain = stand_in.decoder

    def decoder(path):
        image, wb = plain(path)
        return image, [wb[0] * 2 ** camera(int(path.stem[3:]), changes), *wb[1:]]

    stand_in.decoder = decoder


def with_render(stand_in, changes=CHANGES, fail_at=None, nonlinear=False):
    """The stand-in render reads the settings file it is given."""

    def render(args):
        out = Path(args[args.index("-o") + 1])
        index = int(Path(args[2]).stem[3:])
        if index == fail_at:
            return subprocess.CompletedProcess(args, 1, b"", b"boom")
        wb = json.loads(Path(args[args.index("--settings") + 1]).read_text("utf-8"))["wb"]
        rg, bg = colour(index, wb["temp"], wb["tint"], changes, nonlinear)
        level = np.linspace(0.1, 0.4, 96)[None, :, None] * np.ones((64, 1, 1))
        linear = level * np.array([2**rg, 1.0, 2**bg])
        srgb = np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)
        data = np.round(np.clip(srgb, 0, 1) * 255).astype(np.uint8)
        Image.fromarray(data, "RGB").save(out, format="PNG")
        return subprocess.CompletedProcess(args, 0, b"", b"")

    stand_in.render = render


def csv_rows(folder):
    lines = (folder / "frames.csv").read_text("utf-8").splitlines()[1:]
    return [line.split(",") for line in lines]


def white(folder):
    """frame number -> (temp, tint) in `frames.csv`."""
    return {int(r[0]): (float(r[5]), float(r[6])) for r in csv_rows(folder)}


def step_at(rows, n, nonlinear=False):
    """The (rg, bg) step of the stand-in render from frame ``n - 1`` to ``n`` as written."""
    before = colour(n - 1, *rows[n - 1], nonlinear=nonlinear)
    after = colour(n, *rows[n], nonlinear=nonlinear)
    return after[0] - before[0], after[1] - before[1]


def worst_excess(rows, nonlinear=False):
    """How far the step at the places is over 0.01 plus the share spread over every frame."""
    excess = []
    for place in (FIRST, SECOND):
        share = step_at(rows, place + 1, nonlinear)
        step = step_at(rows, place, nonlinear)
        excess += [abs(step[i]) - 0.01 - abs(share[i]) for i in (0, 1)]
    return max(excess)


def places_are_cancelled(rows, nonlinear=False):
    """The step at each place is within 0.01 plus the share spread over every frame (LC-AC20)."""
    assert worst_excess(rows, nonlinear) <= 1e-9


def set_keys(stand_in, tmp_path, positions):
    """Make the key frames of the project the photos at ``positions`` (after steps 1 and 2)."""
    path = tmp_path / "proj" / "project.json"
    data = json.loads(path.read_text("utf-8"))
    data["keyframes"] = {f"DSC{n:04d}.ARW": {} for n in positions}
    path.write_text(json.dumps(data), "utf-8")
    stand_in.catalog = {name: 11 + i for i, name in enumerate(sorted(data["keyframes"]))}


def step4(stand_in, tmp_path, *extra):
    return go(stand_in, tmp_path, "--from", "3", "--to", "4", *extra)


def test_without_the_option_nothing_changes_and_nothing_is_rendered(rig, tmp_path, capsys):  # noqa: F811
    plain_folder = tmp_path / "plain"
    plain_folder.mkdir()
    prepare(rig, plain_folder)
    assert step4(rig, plain_folder, "--no-wb-compensate") == 0
    with_camera(rig)
    with_render(rig)
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert step4(rig, tmp_path, "--no-wb-compensate") == 0
    assert rig.result.wb_compensation is None
    assert rig.calls_of("render") == []
    assert "已补偿" not in capsys.readouterr().out
    for rel in ("frames.csv", "cache/frames.csv"):
        assert (tmp_path / "proj" / rel).read_bytes() == (plain_folder / "proj" / rel).read_bytes()
    assert step4(rig, tmp_path, "--no-wb-compensate", "--json") == 0
    assert summary_of(capsys)["wb_compensation"] is None


def ramp(stand_in, tmp_path):
    """The key frames have different base temperatures (4800 K at the first, 5000 K at the last)."""
    folder = tmp_path / "proj"
    names = sorted(json.loads((folder / "project.json").read_text("utf-8"))["keyframes"])
    for i, name in enumerate(names):
        graded = copy.deepcopy(BASE)
        graded["wb"]["temp"] = 4800.0 + 200.0 * i / (len(names) - 1)
        stand_in.gradings[stand_in.catalog[name]] = graded


def compensated_run(stand_in, tmp_path, capsys, varied=False, **render):
    with_camera(stand_in)
    with_render(stand_in, **render)
    prepare(stand_in, tmp_path)
    if varied:
        ramp(stand_in, tmp_path)
    before = listing(stand_in.footage)
    capsys.readouterr()
    code = step4(stand_in, tmp_path, "--wb-compensate")
    assert listing(stand_in.footage) == before
    return code, capsys.readouterr().out


def test_both_places_are_compensated(rig, tmp_path, capsys):  # noqa: F811
    code, out = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    folder = tmp_path / "proj"
    items = rig.result.wb_compensation
    assert [(i["frame"], i["file"]) for i in items] == [
        (FIRST, f"DSC{FIRST:04d}.ARW"),
        (SECOND, f"DSC{SECOND:04d}.ARW"),
    ]
    assert [i["delta"] for i in items] == pytest.approx([0.137, 0.02])
    assert all(i["applied"] and max(map(abs, i["residual"])) <= 0.01 for i in items)
    lines = out.splitlines()
    line = next(x for x in lines if x.startswith("已补偿 2 处"))
    assert f"第 {FIRST} 帧 DSC{FIRST:04d}.ARW" in line and "其中 1 处没有" not in line
    assert line.endswith("；其中 1 处变化较小，上面没有提示）。")
    assert "相机白平衡在剪辑范围内变了 1 处" in out  # the other place is not in the LC-R14 line
    jumps = next(i for i, x in enumerate(lines) if x.startswith("步骤 4/7 过渡: 完成"))
    assert jumps < lines.index(line)

    rows = white(folder)
    base = (BASE["wb"]["temp"], BASE["wb"]["tint"])
    assert rows[4] == base and rows[30] == base  # the key frames are as graded
    assert any(rows[n] != base for n in range(5, 30))
    places_are_cancelled(rows)

    calls = rig.calls_of("render")
    assert calls and all("--library" not in a for a in calls)
    for args in calls:
        assert Path(args[args.index("-o") + 1]).parent == folder / "cache" / "wb-compensate"
    assert not (folder / "cache" / "wb-compensate").exists()
    assert not [p for p in folder.rglob("*") if p.name.startswith("DSC") and "-" in p.stem]


def test_the_line_has_no_small_change_remark_when_all_places_are_above_the_threshold(  # noqa: F811
    rig,  # noqa: F811
    tmp_path,
    capsys,
):
    with_camera(rig, {FIRST: 0.137, SECOND: 0.1})
    with_render(rig, {FIRST: 0.137, SECOND: 0.1})
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("已补偿 2 处"))
    assert "变化较小" not in line and line.endswith("DSC0022.ARW）。")
    assert "相机白平衡在剪辑范围内变了 2 处" in out


def test_only_temp_and_tint_change_and_the_first_frame_stays(rig, tmp_path, capsys, monkeypatch):  # noqa: F811
    from lapse.headless import _Run

    seen = {}
    original = _Run.compensate_white_balance

    def spy(self):
        seen["before"] = copy.deepcopy([f.params for f in self.frames])
        original(self)
        seen["after"] = [f.params for f in self.frames]

    monkeypatch.setattr(_Run, "compensate_white_balance", spy)
    code, _ = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    before, after = seen["before"], seen["after"]
    assert before[0] == after[0]
    assert before != after
    for old, new in zip(before, after, strict=True):
        assert "scale" not in new["wb"]
        assert {k: v for k, v in old.items() if k != "wb"} == {
            k: v for k, v in new.items() if k != "wb"
        }
        assert {k: v for k, v in old["wb"].items() if k not in ("temp", "tint")} == {
            k: v for k, v in new["wb"].items() if k not in ("temp", "tint")
        }


def test_a_small_change_gives_an_empty_list_and_no_render(rig, tmp_path, capsys):  # noqa: F811
    with_camera(rig, {FIRST: 0.005})
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    assert rig.result.wb_compensation == []
    assert rig.calls_of("render") == []
    assert "已补偿" not in capsys.readouterr().out


def test_a_kelvin_read_back_is_not_compensated(rig, tmp_path, capsys):  # noqa: F811
    with_camera(rig)
    with_render(rig)
    prepare(rig, tmp_path, kelvin=True)
    capsys.readouterr()
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    assert rig.result.wb_compensation is None
    assert rig.calls_of("render") == []
    assert "已补偿" not in capsys.readouterr().out


def test_a_failed_trial_render_leaves_that_place_alone(rig, tmp_path, capsys):  # noqa: F811
    code, out = compensated_run(rig, tmp_path, capsys, fail_at=FIRST)
    assert code == 0
    first, second = rig.result.wb_compensation
    assert first["applied"] is False and first["residual"] is None
    assert second["applied"] is True
    line = next(x for x in out.splitlines() if x.startswith("已补偿"))
    assert f"其中 1 处没有完全补偿：第 {FIRST} 帧 试渲染失败" in line
    rows = white(tmp_path / "proj")
    assert abs(step_at(rows, SECOND)[0]) <= 0.01 + abs(step_at(rows, SECOND + 1)[0]) + 1e-9
    assert abs(step_at(rows, FIRST)[0]) > 0.1  # the place left alone still jumps
    assert not (tmp_path / "proj" / "cache" / "wb-compensate").exists()


def test_the_place_after_a_failed_one_is_measured_against_the_frame_as_written(  # noqa: F811
    rig,  # noqa: F811
    tmp_path,
    capsys,
):
    code, _ = compensated_run(rig, tmp_path, capsys, fail_at=FIRST)
    assert code == 0
    rows = white(tmp_path / "proj")
    step, share = step_at(rows, SECOND), step_at(rows, SECOND + 1)
    assert abs(step[0]) <= 0.01 + abs(share[0]) + 1e-9
    assert abs(step[1]) <= 0.01 + abs(share[1]) + 1e-9


def test_too_few_usable_pixels_skips_the_place(rig, tmp_path, capsys):  # noqa: F811
    with_camera(rig)
    with_render(rig)
    plain = rig.render

    def washed_out(args):
        done = plain(args)
        out = Path(args[args.index("-o") + 1])
        if int(Path(args[2]).stem[3:]) == SECOND:
            Image.fromarray(np.full((64, 96, 3), 255, np.uint8)).save(out, format="PNG")
        return done

    rig.render = washed_out
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    out = capsys.readouterr().out
    first, second = rig.result.wb_compensation
    assert first["applied"] and second["applied"] is False and second["residual"] is None
    assert f"第 {SECOND} 帧 可用像素不足" in out


def test_the_option_is_not_remembered(rig, tmp_path, capsys):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    compensated = (tmp_path / "proj" / "frames.csv").read_bytes()
    rig.calls.clear()
    assert go(rig, tmp_path, "--from", "4", "--to", "4", "--no-wb-compensate") == 0
    assert rig.result.wb_compensation is None and rig.calls_of("render") == []
    plain = (tmp_path / "proj" / "frames.csv").read_bytes()
    assert plain != compensated
    assert all(
        r[5:7] == [str(BASE["wb"]["temp"]), str(BASE["wb"]["tint"])]
        for r in csv_rows(tmp_path / "proj")
    )
    assert go(rig, tmp_path, "--from", "4", "--to", "4") == 0  # off last time, on again
    assert (tmp_path / "proj" / "frames.csv").read_bytes() == compensated


def test_step_4_alone_decides_the_gate_itself(rig, tmp_path, capsys):  # noqa: F811
    with_camera(rig)
    with_render(rig)
    prepare(rig, tmp_path)
    assert step4(rig, tmp_path, "--no-wb-compensate") == 0
    rig.calls.clear()
    assert go(rig, tmp_path, "--from", "4", "--to", "4") == 0
    assert len(rig.result.wb_compensation) == 2
    assert rig.result.wb_jumps is None


def test_the_summary_and_help_have_the_option(rig, tmp_path, capsys):  # noqa: F811
    with_camera(rig)
    with_render(rig)
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert step4(rig, tmp_path, "--wb-compensate", "--json") == 0
    summary = summary_of(capsys)
    assert [i["frame"] for i in summary["wb_compensation"]] == [FIRST, SECOND]
    assert summary["wb_compensation"] == rig.result.wb_compensation
    with pytest.raises(SystemExit):
        go(rig, tmp_path, "--help")
    out = capsys.readouterr().out
    assert "--wb-compensate" in out and "--no-wb-compensate" in out and "on by default" in out


def test_mcp_run_and_status(bench):  # noqa: F811
    async def scenario():
        params = bench.params()
        params.env["RIG_WB_JUMP"] = "20"
        async with Client(params) as client:
            plain = await complete_run(client, bench, range=[4, 30], wb_compensate=False)
            assert plain["wb_compensation"] is None
            assert plain["outcome"]["summary"]["wb_compensation"] is None
            status = await complete_run(client, bench, range=[4, 30])
            places = status["wb_compensation"]
            assert [(p["frame"], p["file"], p["applied"]) for p in places] == [
                (20, "DSC0020.ARW", True)
            ]
            assert status["outcome"]["summary"]["wb_compensation"] == places
            again = (await call(client, "status", project=str(bench.project))).structured_content
            assert again["wb_compensation"] == places

    drive(scenario())


def test_lc_ac21_is_registered_and_names_a_missing_variable(monkeypatch):
    import importlib.util

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("review_lc_ac21", root / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    assert review.RECIPES["LC-AC21"] is review.lc_ac21
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    with pytest.raises(SystemExit, match="LAPSE_LIGHTCRAFT_CLI"):
        review.RECIPES["LC-AC21"]()


def trial_calls(stand_in):
    return [a for a in stand_in.calls_of("render") if "wb-compensate" in str(a[a.index("-o") + 1])]


def test_varied_base_temperatures_are_carried_across_the_places(rig, tmp_path, capsys):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys, varied=True)
    assert code == 0
    assert all(
        i["applied"] and max(map(abs, i["residual"])) <= 0.01 for i in rig.result.wb_compensation
    )
    rows = white(tmp_path / "proj")
    assert rows[4][0] != rows[30][0]  # the base white balance is not the same everywhere
    assert rows[4] == (4800.0, BASE["wb"]["tint"]) and rows[30] == (5000.0, BASE["wb"]["tint"])
    places_are_cancelled(rows)


@pytest.mark.parametrize("varied", [False, True])
def test_step_5_alone_uses_the_compensation_of_step_4(rig, tmp_path, capsys, varied):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys, varied=varied)
    assert code == 0
    folder = tmp_path / "proj"
    rows = white(folder)
    record = folder / "cache" / "wb_compensation.json"
    assert record.exists()
    rig.calls.clear()
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    assert trial_calls(rig) == []
    for n in range(4, 31):
        wb = json.loads((folder / "settings" / f"DSC{n:04d}.json").read_text("utf-8"))["wb"]
        assert (wb["temp"], wb["tint"]) == rows[n]
        assert "scale" not in wb
    # step 4 with the option off removes the record, and step 5 then writes the plain values
    assert go(rig, tmp_path, "--from", "4", "--to", "4", "--no-wb-compensate") == 0
    assert not record.exists()
    assert go(rig, tmp_path, "--from", "5", "--to", "5", "--no-wb-compensate") == 0
    wb = json.loads((folder / "settings" / f"DSC{FIRST + 1:04d}.json").read_text("utf-8"))["wb"]
    assert (wb["temp"], wb["tint"]) == white(folder)[FIRST + 1] != rows[FIRST + 1]


def test_no_record_when_no_place_is_compensated(rig, tmp_path, capsys):  # noqa: F811
    with_camera(rig, {FIRST: 0.005})
    prepare(rig, tmp_path)
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    assert not (tmp_path / "proj" / "cache" / "wb_compensation.json").exists()


def test_a_record_for_other_photos_is_ignored_and_step_4_is_stale(rig, tmp_path, capsys):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    folder = tmp_path / "proj"
    record = folder / "cache" / "wb_compensation.json"
    data = json.loads(record.read_text("utf-8"))
    data["places"][0]["file"] = "DSC0099.ARW"
    record.write_text(json.dumps(data), "utf-8")
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    wb = json.loads((folder / "settings" / f"DSC{FIRST + 1:04d}.json").read_text("utf-8"))["wb"]
    assert (wb["temp"], wb["tint"]) == (BASE["wb"]["temp"], BASE["wb"]["tint"])
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 2  # step 4 is out of date now
    assert "步骤 4 过渡 已过期,需要先执行步骤 4" in capsys.readouterr().err


def test_an_ignored_record_is_reported_and_names_step_4(rig, tmp_path, capsys):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    folder = tmp_path / "proj"
    record = folder / "cache" / "wb_compensation.json"
    data = json.loads(record.read_text("utf-8"))
    data["places"][0]["file"] = "DSC0099.ARW"
    record.write_text(json.dumps(data), "utf-8")
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    out = capsys.readouterr().out
    assert "步骤 4 的白平衡补偿记录" in out and "步骤 1" not in out.split("步骤 4 的")[1]
    project = open_project(folder).project
    assert project.workflow.upstream_causes(4) == [4]
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "6", "--to", "6") == 2
    err = capsys.readouterr().err
    assert "步骤 4" in err and "步骤 1" not in err and "需要先执行步骤 4" in err
    assert go(rig, tmp_path, "--from", "4", "--to", "4") == 0
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0


def bad_records(good):
    def edit(change):
        data = json.loads(json.dumps(good))
        change(data)
        return json.dumps(data)

    return {
        "infinity": edit(lambda d: d["places"][0]["ratio"].__setitem__(0, float("inf"))),
        "ratio2": edit(lambda d: d["places"][0].update(ratio=[1.0, 1.0])),
        "ratio4": edit(lambda d: d["places"][0].update(ratio=[1.0, 1.0, 1.0, 1.0])),
        "zero": edit(lambda d: d["places"][0]["ratio"].__setitem__(1, 0)),
        "negative": edit(lambda d: d["places"][0]["ratio"].__setitem__(2, -1.0)),
        "float frame": edit(lambda d: d["places"][0].update(frame=float(FIRST))),
        "outside": edit(lambda d: d["places"][0].update(frame=999)),
        "huge integer": edit(lambda d: d["places"][0]["ratio"].__setitem__(0, 10**400)),
        "nested": "[" * 100000 + "]" * 100000,
        "top level list": "[1, 2]",
        "top level number": "7",
        "truncated": json.dumps(good)[:-9],
        "empty": "",
    }


@pytest.mark.parametrize(
    "name",
    [
        "infinity",
        "ratio2",
        "ratio4",
        "zero",
        "negative",
        "float frame",
        "outside",
        "huge integer",
        "nested",
        "top level list",
        "top level number",
        "truncated",
        "empty",
    ],
)
def test_an_invalid_record_is_rejected_as_a_whole(rig, tmp_path, capsys, name):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    folder = tmp_path / "proj"
    record = folder / "cache" / "wb_compensation.json"
    record.write_text(bad_records(json.loads(record.read_text("utf-8")))[name], "utf-8")
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    out = capsys.readouterr().out
    assert "步骤 4 的白平衡补偿记录" in out
    for n in (FIRST, FIRST + 1, SECOND + 1):  # not applied, not even in part
        wb = json.loads((folder / "settings" / f"DSC{n:04d}.json").read_text("utf-8"))["wb"]
        assert (wb["temp"], wb["tint"]) == (BASE["wb"]["temp"], BASE["wb"]["tint"])
    assert open_project(folder).project.workflow.upstream_causes(4) == [4]


def test_spread_values_are_clamped_to_the_slider_range(rig, tmp_path, capsys):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    folder = tmp_path / "proj"
    record = folder / "cache" / "wb_compensation.json"
    data = json.loads(record.read_text("utf-8"))
    data["places"][0].update(ratio=[1e-6, 1.0, 1e6])
    record.write_text(json.dumps(data), "utf-8")
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    for n in range(5, 30):
        wb = json.loads((folder / "settings" / f"DSC{n:04d}.json").read_text("utf-8"))["wb"]
        assert 2000.0 <= wb["temp"] <= 50000.0 and -150.0 <= wb["tint"] <= 150.0


def test_an_unstartable_program_or_unreadable_image_leaves_the_place_alone(  # noqa: F811
    rig,  # noqa: F811
    tmp_path,
    capsys,
):
    with_camera(rig)
    with_render(rig)
    plain = rig.render

    def unreadable(args):
        done = plain(args)
        if int(Path(args[2]).stem[3:]) == FIRST:
            Path(args[args.index("-o") + 1]).write_bytes(b"not an image")
        return done

    rig.render = unreadable
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    first, second = rig.result.wb_compensation
    assert first["applied"] is False and second["applied"] is True
    assert not (tmp_path / "proj" / "cache" / "wb-compensate").exists()


LAYOUTS = {
    "before": [5, 8],
    "between": [4, 17, 30],
    "after": [26, 29],
    "one": [17],
    "one before": [6],
    "one after": [28],
}


@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_key_frames_keep_their_values_and_the_places_are_cancelled(  # noqa: F811
    rig,  # noqa: F811
    tmp_path,
    capsys,
    layout,
):
    keys = LAYOUTS[layout]
    with_camera(rig)
    with_render(rig)
    prepare(rig, tmp_path)
    set_keys(rig, tmp_path, keys)
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    folder = tmp_path / "proj"
    rows = white(folder)
    assert [i["applied"] for i in rig.result.wb_compensation] == [True, True]
    places_are_cancelled(rows)
    assert go(rig, tmp_path, "--from", "4", "--to", "4", "--no-wb-compensate") == 0  # option off
    plain = white(folder)
    assert all(rows[k] == plain[k] for k in keys)
    assert any(rows[n] != plain[n] for n in range(4, 31) if n not in keys)
    # with the option again and a step 5 alone: the same values, no trial render
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    rig.calls.clear()
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    assert trial_calls(rig) == []
    for n in range(4, 31):
        wb = json.loads((folder / "settings" / f"DSC{n:04d}.json").read_text("utf-8"))["wb"]
        assert (wb["temp"], wb["tint"]) == rows[n]


def nonlinear_run(stand_in, tmp_path, keys):
    with_camera(stand_in)
    with_render(stand_in, nonlinear=True)
    prepare(stand_in, tmp_path)
    set_keys(stand_in, tmp_path, keys)
    assert step4(stand_in, tmp_path, "--wb-compensate") == 0
    return white(tmp_path / "proj")


@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_a_response_that_is_not_multiplicative_is_verified_after_the_distribution(  # noqa: F811
    rig,  # noqa: F811
    tmp_path,
    capsys,
    layout,
):
    rows = nonlinear_run(rig, tmp_path, LAYOUTS[layout])
    places_are_cancelled(rows, nonlinear=True)
    for item in rig.result.wb_compensation:
        assert item["applied"] and max(map(abs, item["residual"])) <= 0.01
    # the record keeps the corrected ratios: a step 5 alone writes the same values, no render
    rig.calls.clear()
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    assert trial_calls(rig) == []
    folder = tmp_path / "proj"
    for n in range(4, 31):
        wb = json.loads((folder / "settings" / f"DSC{n:04d}.json").read_text("utf-8"))["wb"]
        assert (wb["temp"], wb["tint"]) == rows[n]


def test_without_the_verification_a_layout_is_over_the_bound(rig, tmp_path, capsys, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        wb_compensate,
        "_verify",
        lambda render, frames, steps, resp, keys, items, reasons, rec, tick: (
            wb_compensate._spread_frames(frames, steps, keys)
        ),
    )
    over = []
    for name, keys in LAYOUTS.items():
        folder = tmp_path / name
        folder.mkdir()
        rows = nonlinear_run(rig, folder, keys)
        over.append(worst_excess(rows, nonlinear=True))
        rig.calls.clear()
    assert max(over) > 0.001, over


def flat(rows):
    return [x for n in sorted(rows) for x in rows[n]]


def washed_out_at(stand_in, calls, index):
    """The render of call ``index`` (counted in ``calls``) is an image without usable pixels."""
    plain = stand_in.render

    def render(args):
        done = plain(args)
        calls.append(args)
        if len(calls) - 1 == index:
            out = Path(args[args.index("-o") + 1])
            Image.fromarray(np.full((64, 96, 3), 255, np.uint8)).save(out, format="PNG")
        return done

    stand_in.render = render


def fail_at_call(stand_in, calls, index):
    """The render of call ``index`` (counted in ``calls``) exits with an error."""
    plain = stand_in.render

    def render(args):
        calls.append(args)
        if len(calls) - 1 == index:
            return subprocess.CompletedProcess(args, 1, b"", b"boom")
        return plain(args)

    stand_in.render = render


def clean_calls(stand_in, tmp_path, capsys):
    """A compensated run of the two places; the number of renders and the frames written."""
    with_camera(stand_in)
    with_render(stand_in)
    prepare(stand_in, tmp_path)
    calls = []
    plain = stand_in.render
    stand_in.render = lambda args: (calls.append(args), plain(args))[1]
    capsys.readouterr()
    assert step4(stand_in, tmp_path, "--wb-compensate") == 0
    return len(calls), white(tmp_path / "proj"), stand_in.result.wb_compensation


def ratios(folder):
    """frame number -> ratio of the places in `cache/wb_compensation.json`."""
    record = json.loads((folder / "proj" / "cache" / "wb_compensation.json").read_text("utf-8"))
    return {p["frame"]: p["ratio"] for p in record["places"]}


def solve_only(monkeypatch):
    """No verification: the frames carry the solved ratios."""
    monkeypatch.setattr(
        wb_compensate,
        "_verify",
        lambda render, frames, steps, resp, keys, items, reasons, rec, tick: (
            wb_compensate._spread_frames(frames, steps, keys)
        ),
    )


def verification_run(stand_in, tmp_path, capsys, monkeypatch, make, call):
    """A run whose render call number ``call`` fails with ``make``: ``call`` is "first" for the
    first render of the verification (previous frame of the first place), "second" for the
    second one, "last" for the last render of the run. Returns the items and frames of the run
    without verification, of the run with it, those of the failing run and its text."""
    for name in ("solved", "clean", "failing"):
        (tmp_path / name).mkdir()
    with monkeypatch.context() as patch:
        solve_only(patch)
        solved_total, solved, solved_items = clean_calls(stand_in, tmp_path / "solved", capsys)
    total, clean, _ = clean_calls(stand_in, tmp_path / "clean", capsys)
    index = {"first": solved_total, "second": solved_total + 1, "last": total - 1}[call]
    with_render(stand_in)
    prepare(stand_in, tmp_path / "failing")
    make(stand_in, [], index)
    capsys.readouterr()
    assert step4(stand_in, tmp_path / "failing", "--wb-compensate") == 0
    out = capsys.readouterr().out
    return (
        solved,
        solved_items,
        clean,
        stand_in.result.wb_compensation,
        white(tmp_path / "failing" / "proj"),
        out,
    )


@pytest.mark.parametrize("call", ["first", "second"])
def test_a_failed_verification_render_keeps_the_solved_ratio_and_goes_on(
    rig,  # noqa: F811
    tmp_path,
    capsys,
    monkeypatch,
    call,
):
    solved, solved_items, clean, items, rows, out = verification_run(
        rig, tmp_path, capsys, monkeypatch, fail_at_call, call
    )
    assert [i["applied"] for i in items] == [True, True]
    assert ratios(tmp_path / "failing")[FIRST] == pytest.approx(ratios(tmp_path / "solved")[FIRST])
    assert ratios(tmp_path / "failing")[SECOND] != pytest.approx(
        ratios(tmp_path / "solved")[SECOND]
    )
    assert items[0]["residual"] == solved_items[0]["residual"]  # nothing was measured for it
    assert max(map(abs, items[1]["residual"])) <= 0.02
    line = next(x for x in out.splitlines() if x.startswith("已补偿"))
    assert f"其中 1 处没有完全补偿：第 {FIRST} 帧 核对时试渲染失败" in line
    assert "可用像素不足" not in line


def test_a_failed_verification_of_the_last_place_is_listed_and_the_first_is_not(
    rig,  # noqa: F811
    tmp_path,
    capsys,
    monkeypatch,
):
    _, _, _, items, _, out = verification_run(
        rig, tmp_path, capsys, monkeypatch, fail_at_call, "last"
    )
    line = next(x for x in out.splitlines() if x.startswith("已补偿"))
    assert (
        f"第 {SECOND} 帧 核对时试渲染失败" in line
        and f"第 {FIRST} 帧" not in line.split("其中")[-1]
    )
    assert items[1]["applied"] is True


@pytest.mark.parametrize("call", ["first", "second"])
def test_too_few_pixels_in_the_verification_are_listed(rig, tmp_path, capsys, monkeypatch, call):  # noqa: F811
    solved, solved_items, _, items, rows, out = verification_run(
        rig, tmp_path, capsys, monkeypatch, washed_out_at, call
    )
    assert [i["applied"] for i in items] == [True, True]
    assert ratios(tmp_path / "failing")[FIRST] == pytest.approx(ratios(tmp_path / "solved")[FIRST])
    assert items[0]["residual"] == solved_items[0]["residual"]
    line = next(x for x in out.splitlines() if x.startswith("已补偿"))
    assert f"其中 1 处没有完全补偿：第 {FIRST} 帧 可用像素不足" in line
    assert "核对时试渲染失败" not in line


def small_render_run(stand_in, tmp_path, capsys):
    """The camera multipliers change by 0.02 at SECOND, the render shows only 0.002 of it."""
    with_camera(stand_in)
    with_render(stand_in, {FIRST: 0.137, SECOND: 0.002})
    prepare(stand_in, tmp_path)
    calls = []
    plain = stand_in.render
    stand_in.render = lambda args: (calls.append(args), plain(args))[1]
    capsys.readouterr()
    assert step4(stand_in, tmp_path, "--wb-compensate") == 0
    return calls, white(tmp_path / "proj"), capsys.readouterr().out


def test_a_place_within_the_start_tolerance_is_measured_and_not_corrected(
    rig,  # noqa: F811
    tmp_path,
    capsys,
    monkeypatch,
):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    calls, rows, out = small_render_run(rig, tmp_path / "a", capsys)
    folder = tmp_path / "a" / "proj"
    _, second = rig.result.wb_compensation
    assert second["applied"] is True
    stems = [Path(a[2]).stem for a in calls]
    assert stems[-2:] == [f"DSC{SECOND - 1:04d}", f"DSC{SECOND:04d}"]  # after the distribution
    found = wbc.chroma_difference(
        _stand_in_picture(SECOND - 1, rows[SECOND - 1]), _stand_in_picture(SECOND, rows[SECOND])
    )
    assert second["residual"] == pytest.approx(list(found[:2]), abs=1e-6)
    record = json.loads((folder / "cache" / "wb_compensation.json").read_text("utf-8"))
    assert [p["frame"] for p in record["places"]] == [FIRST]  # no ratio change, no record entry
    # the verification changes neither the ratios nor the frames of the place
    monkeypatch.setattr(
        wb_compensate,
        "_verify",
        lambda render, frames, steps, resp, keys, items, reasons, rec, tick: (
            wb_compensate._spread_frames(frames, steps, keys)
        ),
    )
    _, plain_rows, _ = small_render_run(rig, tmp_path / "b", capsys)
    assert flat(plain_rows) == pytest.approx(flat(rows))


def _stand_in_picture(n, white_at, changes=None, nonlinear=False):
    """The stand-in render of frame ``n`` at the white balance ``white_at``."""
    changes = {FIRST: 0.137, SECOND: 0.002} if changes is None else changes
    rg, bg = colour(n, *white_at, changes, nonlinear)
    level = np.linspace(0.1, 0.4, 96)[None, :, None] * np.ones((64, 1, 1))
    linear = level * np.array([2**rg, 1.0, 2**bg])
    srgb = np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)
    return np.round(np.clip(srgb, 0, 1) * 255).astype(np.uint8)


class _WorseCorrections:
    """`wbc` whose `corrected` moves the tint far away (so a correction makes things worse)."""

    def __getattr__(self, name):
        return getattr(wbc, name)

    @staticmethod
    def corrected(temp, tint, response, residual):
        return wbc.clamp(temp, tint + 40.0)


def nonlinear_verification(stand_in, tmp_path, capsys, monkeypatch, patch=None):
    """The between layout with the nonlinear stand-in, once with verification stubbed out
    (folder "solved") and once verified (folder "verified", ``patch`` replacing `wbc` in
    `wb_compensate`). Returns the number of render calls of the first run, the verification of
    the first place starts after them."""
    for name in ("solved", "verified", "failing"):
        (tmp_path / name).mkdir()
    keys = LAYOUTS["between"]

    def run(folder):
        calls = []
        with_camera(stand_in)
        with_render(stand_in, nonlinear=True)
        plain = stand_in.render
        stand_in.render = lambda args: (calls.append(args), plain(args))[1]
        prepare(stand_in, folder)
        set_keys(stand_in, folder, keys)
        capsys.readouterr()
        assert step4(stand_in, folder, "--wb-compensate") == 0
        return len(calls)

    with monkeypatch.context() as stub:
        solve_only(stub)
        solved_total = run(tmp_path / "solved")
    if patch:
        monkeypatch.setattr(wb_compensate, "wbc", patch)
    verified_total = run(tmp_path / "verified")
    assert verified_total - solved_total > 4  # the first place is corrected at least once
    return solved_total


def fail_after_first_attempt(stand_in, tmp_path, capsys, monkeypatch, patch, how):
    solved_total = nonlinear_verification(stand_in, tmp_path, capsys, monkeypatch, patch)
    with_render(stand_in, nonlinear=True)
    calls = []
    how(stand_in, calls, solved_total + 2)
    prepare(stand_in, tmp_path / "failing")
    set_keys(stand_in, tmp_path / "failing", LAYOUTS["between"])
    capsys.readouterr()
    assert step4(stand_in, tmp_path / "failing", "--wb-compensate") == 0
    return capsys.readouterr().out


def expected_residual(folder, place):
    """The measurement of ``place`` in the frames of ``folder`` (frames.csv)."""
    rows = white(folder / "proj")
    found = wbc.chroma_difference(
        _stand_in_picture(place - 1, rows[place - 1], CHANGES, True),
        _stand_in_picture(place, rows[place], CHANGES, True),
    )
    return list(found[:2])


@pytest.mark.parametrize("how", [fail_at_call, washed_out_at])
def test_a_failed_verification_after_a_correction_keeps_the_best_ratio_and_its_residual(  # noqa: F811
    rig,  # noqa: F811
    tmp_path,
    capsys,
    monkeypatch,
    how,
):
    out = fail_after_first_attempt(rig, tmp_path, capsys, monkeypatch, None, how)
    item = rig.result.wb_compensation[0]
    assert item["applied"] is True
    # the kept ratio is the one measured first, the solved one, and the residual is its own
    assert ratios(tmp_path / "failing")[FIRST] == pytest.approx(ratios(tmp_path / "solved")[FIRST])
    assert item["residual"] == pytest.approx(expected_residual(tmp_path / "solved", FIRST))
    assert max(map(abs, item["residual"])) > 0.01  # that is why it was corrected
    line = next(x for x in out.splitlines() if x.startswith("已补偿"))
    reason = "核对时试渲染失败" if how is fail_at_call else "可用像素不足"
    assert f"第 {FIRST} 帧 {reason}" in line


def test_a_correction_that_makes_it_worse_is_not_kept(rig, tmp_path, capsys, monkeypatch):  # noqa: F811
    nonlinear_verification(rig, tmp_path, capsys, monkeypatch, patch=_WorseCorrections())
    item = rig.result.wb_compensation[0]
    assert ratios(tmp_path / "verified")[FIRST] == pytest.approx(ratios(tmp_path / "solved")[FIRST])
    assert item["residual"] == pytest.approx(expected_residual(tmp_path / "solved", FIRST))
    assert white(tmp_path / "verified" / "proj")[FIRST] == pytest.approx(
        white(tmp_path / "solved" / "proj")[FIRST]
    )


def settings_of(folder):
    return {p.name: p.read_bytes() for p in (folder / "settings").glob("DSC*.json")}


def test_the_record_has_frame_file_and_ratio_only(rig, tmp_path, capsys):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    record = json.loads((tmp_path / "proj" / "cache" / "wb_compensation.json").read_text("utf-8"))
    assert sorted(record) == ["clip_range", "places"]
    assert [p["frame"] for p in record["places"]] == [FIRST, SECOND]
    for place in record["places"]:
        assert sorted(place) == ["file", "frame", "ratio"]


@pytest.mark.parametrize("extra", ["numbers", "string", "null", "nan"])
def test_a_record_with_temp_and_tint_is_applied_by_its_ratio_alone(rig, tmp_path, capsys, extra):  # noqa: F811
    code, _ = compensated_run(rig, tmp_path, capsys)
    assert code == 0
    folder = tmp_path / "proj"
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    expected = settings_of(folder)
    rows = white(folder)
    record = folder / "cache" / "wb_compensation.json"
    data = json.loads(record.read_text("utf-8"))
    for place in data["places"]:
        place.update(
            {
                "numbers": {"temp": rows[place["frame"]][0], "tint": rows[place["frame"]][1]},
                "string": {"temp": "x", "tint": "y"},
                "null": {"temp": None, "tint": None},
                "nan": {"temp": float("nan"), "tint": float("inf")},
            }[extra]
        )
    record.write_text(json.dumps(data), "utf-8")
    for p in (folder / "settings").glob("DSC*.json"):
        p.unlink()
    rig.calls.clear()
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    assert "步骤 4 的白平衡补偿记录" not in capsys.readouterr().out
    assert settings_of(folder) == expected
    assert trial_calls(rig) == []


def test_wb_record_ignored_is_false_unless_a_present_record_is_not_applied(rig, tmp_path, capsys):  # noqa: F811
    with_camera(rig)
    with_render(rig)
    prepare(rig, tmp_path)
    folder = tmp_path / "proj"
    record = folder / "cache" / "wb_compensation.json"
    capsys.readouterr()
    assert step4(rig, tmp_path, "--no-wb-compensate") == 0
    assert rig.result.wb_record_ignored is False  # step 4 with the option off
    assert go(rig, tmp_path, "--from", "5", "--to", "5", "--json", "--no-wb-compensate") == 0
    assert rig.result.wb_record_ignored is False  # no record
    assert summary_of(capsys)["wb_record_ignored"] is False
    assert step4(rig, tmp_path, "--wb-compensate", "--json") == 0
    assert rig.result.wb_record_ignored is False
    assert summary_of(capsys)["wb_record_ignored"] is False
    assert go(rig, tmp_path, "--from", "5", "--to", "5", "--json") == 0
    assert rig.result.wb_record_ignored is False  # a valid record, applied
    assert summary_of(capsys)["wb_record_ignored"] is False
    good = record.read_text("utf-8")
    other_photos = json.loads(good)
    other_photos["places"][0]["file"] = "DSC0099.ARW"
    other_range = json.loads(good)
    other_range["clip_range"] = [5, 30]
    for text in (json.dumps(other_photos), json.dumps(other_range), "[1, 2]", ""):
        record.write_text(text, "utf-8")
        assert step4(rig, tmp_path, "--wb-compensate", "--json") == 0
        record.write_text(text, "utf-8")
        capsys.readouterr()
        assert go(rig, tmp_path, "--from", "5", "--to", "5", "--json") == 0
        assert rig.result.wb_record_ignored is True
        assert summary_of(capsys)["wb_record_ignored"] is True
        record.write_text(good, "utf-8")
        assert step4(rig, tmp_path, "--wb-compensate", "--json") == 0
        assert rig.result.wb_record_ignored is False
        capsys.readouterr()


async def step_5(client, harness, to_step=5):
    args = harness.args(from_step=5, to_step=to_step)
    del args["range"]
    await call(client, "run", **args)
    status = await finished(client, harness.project)
    assert status["outcome"]["state"] == "done", status["outcome"]
    return status


def test_mcp_status_has_wb_record_ignored(bench):  # noqa: F811
    async def scenario():
        params = bench.params()
        params.env["RIG_WB_JUMP"] = "20"
        async with Client(params) as client:
            plain = await complete_run(client, bench, range=[4, 30], wb_compensate=False)
            assert plain["wb_record_ignored"] is False
            status = await complete_run(client, bench, range=[4, 30])
            assert status["wb_record_ignored"] is False
            record = bench.project / "cache" / "wb_compensation.json"
            place = {"frame": 20, "file": "DSC0020.ARW", "ratio": [1.01, 1.0, 0.99]}
            good = json.dumps({"clip_range": [4, 30], "places": [place]})
            record.write_text(good, "utf-8")
            applied = await step_5(client, bench)
            assert applied["wb_record_ignored"] is False
            record.write_text(good.replace("DSC0020", "DSC0099"), "utf-8")
            ignored = await step_5(client, bench)
            assert ignored["wb_record_ignored"] is True
            assert ignored["outcome"]["summary"]["wb_record_ignored"] is True
            again = (await call(client, "status", project=str(bench.project))).structured_content
            assert again["wb_record_ignored"] is True

    drive(scenario())


def test_mcp_status_shows_wb_record_ignored_while_the_run_is_active(bench):  # noqa: F811
    async def scenario():
        async with Client(bench.params(hold=True)) as client:
            await complete_run(client, bench, range=[4, 30], to_step=6)
            record = bench.project / "cache" / "wb_compensation.json"
            place = {"frame": 20, "file": "DSC0099.ARW", "ratio": [1.01, 1.0, 0.99]}
            record.write_text(json.dumps({"clip_range": [4, 30], "places": [place]}), "utf-8")
            args = bench.args(from_step=5, to_step=7)
            del args["range"]
            await call(client, "run", **args)
            await held(client, bench)  # step 7 is rendering: the run is still active
            status = (await call(client, "status", project=str(bench.project))).structured_content
            assert status["running"] is True
            assert status["wb_record_ignored"] is True
            bench.hold.unlink()
            done = await finished(client, bench.project)
            assert done["wb_record_ignored"] is True
            assert done["outcome"]["summary"]["wb_record_ignored"] is True

    drive(scenario())


# LC-AC24: the default, the switch against the result of step 4 (LC-R15 item 11), the progress
# events (item 12) and `complete` / `reason` (item 8).

SWITCH_LINE = "白平衡补偿的开关和上次步骤 4 的结果不一致，从步骤 4 重做。"


def frames_text(tmp_path):
    return (tmp_path / "proj" / "frames.csv").read_bytes()


def record_of(tmp_path):
    return tmp_path / "proj" / "cache" / "wb_compensation.json"


def test_the_default_compensates_and_the_flag_is_the_default(rig, tmp_path, capsys):  # noqa: F811
    from lapse.headless import RunOptions

    assert RunOptions(rig.footage, tmp_path / "p", tmp_path / "o.mp4").wb_compensate is True
    with_camera(rig)
    with_render(rig)
    prepare(rig, tmp_path)
    capsys.readouterr()
    assert step4(rig, tmp_path) == 0
    assert len(rig.result.wb_compensation) == 2 and rig.calls_of("render")
    default = frames_text(tmp_path)
    assert step4(rig, tmp_path, "--wb-compensate") == 0
    assert frames_text(tmp_path) == default
    assert rig.result.wb_switch_changed is False
    off = tmp_path / "off"
    off.mkdir()
    prepare(rig, off)
    rig.calls.clear()
    assert step4(rig, off, "--no-wb-compensate") == 0
    assert rig.result.wb_compensation is None and rig.calls_of("render") == []
    assert frames_text(off) != default


def test_the_jump_line_points_to_the_next_line_only_when_compensated(rig, tmp_path, capsys):  # noqa: F811
    _, out = compensated_run(rig, tmp_path, capsys)
    line = next(x for x in out.splitlines() if x.startswith(LINE))
    assert line.endswith(
        "，补偿情况见下一行。LightCraft 对这台相机用的是相对白平衡；拍摄时把白平衡固定可以避免。"
    )
    assert "可能跳色" not in out
    assert out.splitlines()[out.splitlines().index(line) + 1].startswith("已补偿 2 处")
    capsys.readouterr()
    assert step4(rig, tmp_path, "--no-wb-compensate") == 0
    assert "，成片在这些位置可能跳色。" in capsys.readouterr().out


def finished_project(stand_in, tmp_path, capsys, *extra, camera_changes=None):
    """Steps 3 to 5 done with ``extra``; returns nothing, the project is in ``tmp_path``."""
    with_camera(stand_in, camera_changes or CHANGES)
    with_render(stand_in, camera_changes or CHANGES)
    prepare(stand_in, tmp_path)
    assert go(stand_in, tmp_path, "--from", "3", "--to", "5", *extra) == 0
    capsys.readouterr()
    stand_in.calls.clear()


def test_a_project_finished_with_the_switch_off_is_redone_on(rig, tmp_path, capsys):  # noqa: F811
    finished_project(rig, tmp_path, capsys, "--no-wb-compensate")
    off = frames_text(tmp_path)
    assert not record_of(tmp_path).exists()
    assert go(rig, tmp_path, "--from", "4", "--to", "5") == 0
    out = capsys.readouterr().out
    assert rig.result.wb_switch_changed is True
    lines = out.splitlines()
    assert lines.index(SWITCH_LINE) < lines.index("步骤 4/7 过渡: 开始")
    assert len(rig.result.wb_compensation) == 2 and rig.calls_of("render")
    assert frames_text(tmp_path) != off and record_of(tmp_path).exists()
    assert step4(rig, tmp_path, "--json") == 0
    assert summary_of(capsys)["wb_switch_changed"] is False


def test_a_project_finished_on_is_redone_off_and_the_record_goes(rig, tmp_path, capsys):  # noqa: F811
    finished_project(rig, tmp_path, capsys)
    on = frames_text(tmp_path)
    assert record_of(tmp_path).exists()
    assert go(rig, tmp_path, "--from", "4", "--to", "5", "--no-wb-compensate", "--json") == 0
    assert summary_of(capsys)["wb_switch_changed"] is True
    assert rig.result.wb_compensation is None and trial_calls(rig) == []
    assert not record_of(tmp_path).exists()
    off = frames_text(tmp_path)
    assert off != on
    assert all(
        r[5:7] == [str(BASE["wb"]["temp"]), str(BASE["wb"]["tint"])]
        for r in csv_rows(tmp_path / "proj")
    )
    assert step4(rig, tmp_path, "--no-wb-compensate") == 0
    assert rig.result.wb_switch_changed is False and frames_text(tmp_path) == off


def test_a_project_finished_on_is_not_stale_on_and_renders_nothing(rig, tmp_path, capsys):  # noqa: F811
    finished_project(rig, tmp_path, capsys)
    on = frames_text(tmp_path)
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    out = capsys.readouterr().out
    assert rig.result.wb_switch_changed is False and SWITCH_LINE not in out
    assert trial_calls(rig) == [] and frames_text(tmp_path) == on


def all_trials_fail(stand_in):
    stand_in.render = lambda args: subprocess.CompletedProcess(args, 1, b"", b"boom")


def test_all_trials_failed_leaves_an_empty_record_that_is_not_stale(rig, tmp_path, capsys):  # noqa: F811
    with_camera(rig)
    prepare(rig, tmp_path)
    working = rig.render
    all_trials_fail(rig)
    assert step4(rig, tmp_path) == 0
    rig.render = working
    assert [i["applied"] for i in rig.result.wb_compensation] == [False, False]
    assert json.loads(record_of(tmp_path).read_text("utf-8")) == {
        "clip_range": [4, 30],
        "places": [],
    }
    first = frames_text(tmp_path)
    rig.calls.clear()
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    assert rig.result.wb_switch_changed is False and SWITCH_LINE not in capsys.readouterr().out
    assert trial_calls(rig) == []
    assert frames_text(tmp_path) == first
    # an empty record is valid: step 5 alone changes nothing and ignores nothing
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    assert rig.result.wb_record_ignored is False
    assert white(tmp_path / "proj") == {
        n: (BASE["wb"]["temp"], BASE["wb"]["tint"]) for n in range(4, 31)
    }
    for n in range(4, 31):
        settings = tmp_path / "proj" / "settings" / f"DSC{n:04d}.json"
        wb = json.loads(settings.read_text("utf-8"))["wb"]
        assert (wb["temp"], wb["tint"]) == white(tmp_path / "proj")[n]


@pytest.mark.parametrize("case", ["kelvin", "small", "no record"])
@pytest.mark.parametrize("first", ["--wb-compensate", "--no-wb-compensate"])
@pytest.mark.parametrize("then", ["--wb-compensate", "--no-wb-compensate"])
def test_cases_the_switch_does_not_change_are_never_stale(rig, tmp_path, capsys, case, first, then):  # noqa: F811
    with_camera(rig, {FIRST: 0.005} if case == "small" else CHANGES)
    with_render(rig)
    prepare(rig, tmp_path, kelvin=case == "kelvin")
    if case == "no record":
        (tmp_path / "proj" / "cache" / "camera_wb.npy").unlink()
    assert step4(rig, tmp_path, first) == 0
    written = frames_text(tmp_path)
    assert not record_of(tmp_path).exists()
    rig.calls.clear()
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "4", "--to", "4", then) == 0
    assert rig.result.wb_switch_changed is False and SWITCH_LINE not in capsys.readouterr().out
    assert rig.calls_of("render") == []
    assert frames_text(tmp_path) == written
    assert go(rig, tmp_path, "--from", "5", "--to", "5", then) == 0  # step 4 is not stale
    assert rig.result.wb_switch_changed is False


def test_the_staleness_function_calls_nothing_and_a_later_run_is_refused(rig, tmp_path, capsys):  # noqa: F811
    from lapse.headless import cache_names

    finished_project(rig, tmp_path, capsys, "--no-wb-compensate")
    folder = tmp_path / "proj"
    project = open_project(folder).project
    names = cache_names(folder)
    rig.calls.clear()
    assert wb_compensate.wb_switch_changed(folder, project, names, project.clip_range, True)
    assert not wb_compensate.wb_switch_changed(folder, project, names, project.clip_range, False)
    assert rig.calls == []
    before = listing(tmp_path)
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "6", "--to", "6") == 2
    assert "步骤 4 过渡 已过期" in capsys.readouterr().err
    assert listing(tmp_path) == before
    assert rig.calls == []


def compensate_events(stand_in, tmp_path, **render):
    from lapse.headless import RunOptions, run_headless

    with_camera(stand_in)
    with_render(stand_in, **render)
    prepare(stand_in, tmp_path)
    events = []
    options = RunOptions(
        stand_in.footage.resolve(), tmp_path / "proj", tmp_path / "o.mp4", from_step=3, to_step=4
    )
    run_headless(
        options,
        reader=stand_in.reader,
        decoder=stand_in.decoder,
        runner=stand_in,
        out=lambda text: None,
        phase=lambda *event: events.append(event),
    )
    return events


@pytest.mark.parametrize("fail_at", [None, FIRST])
def test_the_compensate_events_count_both_passes(rig, tmp_path, fail_at):  # noqa: F811
    events = compensate_events(rig, tmp_path, fail_at=fail_at)
    counts = [done for name, done, total in events if name == "compensate"]
    assert [t for n, d, t in events if n == "compensate"] == [4] * len(counts)
    assert counts[0] == 0 and counts[-1] == 4 and counts == sorted(counts)
    assert counts.count(0) == 1 and set(counts) >= {0, 4}
    # compensation never uses the name of the white balance read-back
    names = [n for n, d, t in events]
    assert "whitebalance" not in names[names.index("compensate") :]


def test_no_place_gives_no_compensate_event(rig, tmp_path):  # noqa: F811
    from lapse.headless import RunOptions, run_headless

    with_camera(rig, {FIRST: 0.005})
    prepare(rig, tmp_path)
    events = []
    run_headless(
        RunOptions(
            rig.footage.resolve(), tmp_path / "proj", tmp_path / "o.mp4", from_step=3, to_step=4
        ),
        reader=rig.reader,
        decoder=rig.decoder,
        runner=rig,
        out=lambda text: None,
        phase=lambda *event: events.append(event),
    )
    assert events and "compensate" not in [n for n, d, t in events]


def test_complete_and_reason_come_from_the_text(rig, tmp_path, capsys):  # noqa: F811
    code, out = compensated_run(rig, tmp_path, capsys, fail_at=FIRST)
    assert code == 0
    first, second = rig.result.wb_compensation
    assert (first["complete"], first["reason"]) == (False, "试渲染失败")
    assert (second["complete"], second["reason"]) == (True, None)
    line = next(x for x in out.splitlines() if x.startswith("已补偿"))
    assert f"其中 1 处没有完全补偿：第 {FIRST} 帧 {first['reason']}" in line


def test_a_residual_over_the_target_is_incomplete_with_its_text(rig, tmp_path, capsys):  # noqa: F811
    items = [
        {"frame": 5, "file": "a.ARW", "delta": 0.1, "residual": [0.004, -0.002], "applied": True},
        {"frame": 6, "file": "b.ARW", "delta": 0.1, "residual": [0.021, -0.013], "applied": True},
        {"frame": 7, "file": "c.ARW", "delta": 0.1, "residual": None, "applied": False},
    ]
    reasons = {7: wb_compensate.NOT_ENOUGH}
    assert wb_compensate.judge(items, reasons) == [
        (True, None),
        (False, "残差 R/G +0.021、B/G -0.013"),
        (False, "可用像素不足"),
    ]
    line = wb_compensate.compensation_line(items, reasons)
    assert (
        "其中 2 处没有完全补偿：第 6 帧 残差 R/G +0.021、B/G -0.013；第 7 帧 可用像素不足。" in line
    )


def test_mcp_status_has_wb_switch_changed(bench):  # noqa: F811
    async def scenario():
        params = bench.params()
        params.env["RIG_WB_JUMP"] = "20"
        async with Client(params) as client:
            off = await complete_run(client, bench, range=[4, 30], wb_compensate=False)
            assert off["wb_switch_changed"] is False
            on = await complete_run(client, bench, range=[4, 30])
            assert on["wb_switch_changed"] is True
            assert on["outcome"]["summary"]["wb_switch_changed"] is True
            assert [p["frame"] for p in on["wb_compensation"]] == [20]
            again = await complete_run(client, bench, range=[4, 30])
            assert again["wb_switch_changed"] is False
            assert again["outcome"]["summary"]["wb_switch_changed"] is False

    drive(scenario())
