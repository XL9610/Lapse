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
    # steps 2 to 6 only (the stored engine is the fallback now): all skipped, none fails
    code = entry.main([*base, "--from", "2", "--to", "6"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert sum(line.endswith(SKIPPED) for line in captured.out.splitlines()) == 5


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
