"""EXP-R8: a full run with the fallback engine does steps 1 and 7 only, with LightCraft not
configured and a runner that fails if called (CLI path and MCP)."""

import asyncio
import json
import time

import pytest
from mcp import Client

import lapse.__main__ as entry
from lapse import guard, headless, mcp_server
from lapse.core.workflow import Status
from lapse.fallback_render import FallbackDecoder
from tests.test_fallback_render import Stand, failing_runner
from tests.test_run import FOLDER_FRAMES, Rig, load_project

SKIPPED = "已跳过（备用渲染不需要）"


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def bench(tmp_path, monkeypatch):
    footage = tmp_path / "footage"
    footage.mkdir()
    for i in range(FOLDER_FRAMES):
        (footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    rig = Rig(footage)
    stand = Stand()
    stand.exact = True
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    monkeypatch.delenv("LAPSE_FFMPEG", raising=False)
    monkeypatch.setattr(entry, "load_env_local", lambda: None)
    monkeypatch.setattr(
        "lapse.lightcraft.lightcraft_config", lambda: (_ for _ in ()).throw(AssertionError("lc"))
    )
    real = headless.run_headless

    def run_with_stand_ins(options, **kwargs):
        kwargs |= {
            "reader": rig.reader,
            "decoder": rig.decoder,
            "runner": failing_runner,
            "fallback_decoder": FallbackDecoder(stand.camera_wb, stand.decode),
        }
        return real(options, **kwargs)

    monkeypatch.setattr(entry, "run_headless", run_with_stand_ins)
    monkeypatch.setattr(mcp_server, "run_headless", run_with_stand_ins)
    return footage, tmp_path


def cli(bench, capsys, *extra):
    footage, tmp = bench
    out = tmp / "out.mp4"
    code = entry.main(
        ["run", str(footage), "--project", str(tmp / "proj"), "-o", str(out), *extra]
        + ["--engine", "fallback", "--resolution", "1080p"]
    )
    captured = capsys.readouterr()
    return code, out, captured


def test_a_fresh_full_run_makes_the_film_and_names_steps_2_to_6_as_skipped(bench, capsys):
    code, out, captured = cli(bench, capsys)
    assert code == 0, captured.err
    assert out.stat().st_size > 0
    lines = captured.out.splitlines()
    for step in range(2, 7):
        assert any(line.startswith(f"步骤 {step}/7") and line.endswith(SKIPPED) for line in lines)
    assert any(line.startswith("步骤 1/7") and "完成" in line for line in lines)
    assert any(line.startswith("步骤 7/7") and "完成" in line for line in lines)
    assert any(line.startswith("已跳过的步骤: 2、3、4、5、6") and SKIPPED in line for line in lines)
    assert "去闪后最高分" not in captured.out
    workflow = load_project(bench[1]).workflow
    assert workflow.status(1) is Status.DONE and workflow.status(7) is Status.DONE
    assert all(workflow.status(step) is Status.NOT_DONE for step in range(2, 7))


def test_the_json_events_name_the_skipped_steps(bench, capsys):
    code, _, captured = cli(bench, capsys, "--json")
    assert code == 0, captured.err
    events = [json.loads(line) for line in captured.out.splitlines()]
    skipped = [e for e in events if e["event"] == "skipped"]
    assert [e["step"] for e in skipped] == [2, 3, 4, 5, 6]
    assert {e["reason"] for e in skipped} == {SKIPPED}
    summary = events[-1]
    assert summary["event"] == "summary"
    assert summary["skipped"] == [2, 3, 4, 5, 6] and summary["deflicker_ran"] is False
    assert summary["output"] is not None


def test_deflicker_auto_never_runs_step_6(bench, capsys):
    code, _, captured = cli(bench, capsys, "--deflicker", "auto", "--json")
    assert code == 0
    summary = json.loads(captured.out.splitlines()[-1])
    assert summary["deflicker_ran"] is False
    assert summary["top_before"] is None and summary["top_after"] is None
    assert not (bench[1] / "proj" / "deflicker").exists()


def test_deflicker_on_stays_refused_up_front(bench, capsys):
    code, out, captured = cli(bench, capsys, "--deflicker", "on")
    assert code == 2
    assert not out.exists() and not (bench[1] / "proj").exists()


def test_ranges_with_steps_2_to_6_skip_them(bench, capsys):
    footage, tmp = bench
    base = ["run", str(footage), "--project", str(tmp / "proj"), "-o", str(tmp / "out.mp4")]
    assert entry.main([*base, "--to", "1"]) == 0
    capsys.readouterr()
    code = entry.main([*base, "--from", "3", "--engine", "fallback", "--resolution", "1080p"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    lines = captured.out.splitlines()
    assert sum(line.endswith(SKIPPED) for line in lines) == 4
    assert (tmp / "out.mp4").stat().st_size > 0
    # a run that stops before step 7 never skips a step, whatever engine the project stores:
    # steps 2 to 6 start (and fail here, where LightCraft is not available)
    code = entry.main([*base, "--from", "2", "--to", "6"])
    captured = capsys.readouterr()
    assert code != 0
    assert SKIPPED not in captured.out
    assert "步骤 2/7 关键帧: 开始" in captured.out.splitlines()


def test_mcp_full_run_with_the_fallback_skips_steps_2_to_6(bench):
    footage, tmp = bench
    server = mcp_server.build_server(
        mcp_server._State(), Rig(footage).reader, Rig(footage).decoder, failing_runner
    )
    events = []

    async def handler(message):
        events.append(message)

    async def scenario():
        async with Client(server, message_handler=handler) as client:
            args = {
                "footage": str(footage),
                "project": str(tmp / "proj"),
                "output": str(tmp / "mcp.mp4"),
                "engine": "fallback",
                "resolution": "1080p",
            }
            accepted = await client.call_tool("run", args)
            assert not accepted.is_error, accepted.content
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                reply = await client.call_tool("status", {"project": str(tmp / "proj")})
                assert not reply.is_error, reply.content
                status = reply.structured_content
                if not status["running"] and status["outcome"]:
                    return status["outcome"]
                await asyncio.sleep(0.05)
            raise AssertionError("timed out")

    outcome = asyncio.run(asyncio.wait_for(scenario(), 90))
    assert outcome["state"] == "done", outcome
    assert outcome["summary"]["skipped"] == [2, 3, 4, 5, 6]
    assert outcome["summary"]["deflicker_ran"] is False
    assert (tmp / "mcp.mp4").stat().st_size > 0


@pytest.fixture
def lightcraft(tmp_path, monkeypatch):
    """A LightCraft rig for a project that is also exported with the fallback."""
    footage = tmp_path / "footage"
    footage.mkdir()
    for i in range(FOLDER_FRAMES):
        (footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
    monkeypatch.delenv("LAPSE_FFMPEG", raising=False)
    rig = Rig(footage)
    stand = Stand()
    stand.exact = True

    def run(**changes):
        events = []
        options = headless.RunOptions(
            footage=footage, project=tmp_path / "proj", output=tmp_path / "out.mp4", **changes
        )
        headless.check_options(options)
        headless.check_ready(options)
        result = headless.run_headless(
            options,
            reader=rig.reader,
            decoder=rig.decoder,
            runner=rig,
            out=lambda _: None,
            emit=events.append,
            fallback_decoder=FallbackDecoder(stand.camera_wb, stand.decode),
        )
        return result, events

    return rig, run, tmp_path


@pytest.mark.parametrize("first, last", [(1, 2), (3, 4), (5, 5), (6, 6)])
def test_the_ui_step_keys_still_run_after_a_fallback_export(lightcraft, first, last):
    rig, run, tmp = lightcraft
    run(resolution="1080p")
    result, _ = run(from_step=7, engine="fallback", resolution="1080p")
    assert load_project(tmp).export.engine == "fallback"
    calls = len(rig.calls)
    # the exact options of `ui_session.run_job`: a step range and no engine
    result, events = run(from_step=first, to_step=last, deflicker="on" if first == 6 else None)
    assert result.skipped == []
    assert [e["step"] for e in events if e["event"] == "done"] == list(range(first, last + 1))
    assert not [e for e in events if e["event"] == "skipped"]
    workflow = load_project(tmp).workflow
    assert all(workflow.status(step) is Status.DONE for step in range(first, last + 1))
    assert first != 3 or len(rig.calls) > calls


def stamp_corrs(tmp):
    corrs = set()
    for path in (tmp / "proj" / "render").glob("*.stamp"):
        corrs.add(float(path.read_text(encoding="utf-8").split("corr=")[1].split()[0]))
    return corrs


def test_level_strength_is_applied_stored_and_scaled_on_a_fallback_run(bench, capsys):
    footage, tmp = bench
    # a changing exposure gives a non-zero correction
    results = {}
    for strength in (100, 50, 0):
        code, _, captured = cli(bench, capsys, "--level", str(strength))
        assert code == 0, captured.err
        project = load_project(tmp)
        assert project.level.strength == strength and project.level.enabled == (strength > 0)
        results[strength] = stamp_corrs(tmp)
    assert results[0] == {0.0}
    assert results[50] == {c / 2 for c in results[100]}
    assert max(abs(c) for c in results[100]) > 0


def test_curve_is_refused_with_the_fallback_before_any_write(bench, capsys):
    code, out, captured = cli(bench, capsys, "--curve", "linear")
    assert code == 2
    assert "--curve" in captured.err and "固定" in captured.err
    assert not out.exists() and not (bench[1] / "proj").exists()


def test_a_stored_curve_is_not_used_and_not_an_error_with_the_fallback(bench, capsys):
    footage, tmp = bench
    code, _, captured = cli(bench, capsys)
    assert code == 0, captured.err
    path = tmp / "proj" / "project.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["curve"] = "smooth"
    path.write_text(json.dumps(data), encoding="utf-8")
    code, out, captured = cli(bench, capsys, "--range", "0,9")
    assert code == 0, captured.err
    assert load_project(tmp).curve == "smooth"
