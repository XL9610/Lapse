"""WF-AC16 to WF-AC20: the `lapse mcp` server (spec 04 WF-R8), driven through the `mcp` stdio
client. The server is a child process (`tests/mcp_rig.py`) with the stand-ins of `test_run`."""

import asyncio
import hashlib
import io
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from PIL import Image
from test_guard import scan_source
from test_run import FOLDER_FRAMES, Rig, listing

import lapse.__main__ as entry
from lapse import guard, headless
from lapse.lock import LOCK_FILE, process_alive

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
LAUNCH = f"import sys; sys.path.insert(0, {str(TESTS)!r}); import mcp_rig; mcp_rig.main()"
LIMIT = 120
RANGE = [4, 9]


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


class Bench:
    """Folders and the child-server settings of one test."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.footage = tmp_path / "footage"
        self.footage.mkdir()
        for i in range(FOLDER_FRAMES):
            (self.footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
        self.project = tmp_path / "proj"
        self.output = tmp_path / "out.mp4"
        self.hold = tmp_path / "hold"
        self.pids = tmp_path / "pids"
        self.pids.mkdir()

    def params(self, hold=False, portrait=False):
        if hold:
            self.hold.write_text("x")
        env = {
            "RIG_FOOTAGE": str(self.footage),
            "RIG_HOLD": str(self.hold),
            "RIG_PIDS": str(self.pids),
            "LAPSE_LIGHTCRAFT_CLI": str(self.tmp / "lightcraft-cli"),
            "PYTHONUTF8": "1",
        }
        if portrait:
            env["RIG_PORTRAIT"] = "1"
        return StdioServerParameters(command=sys.executable, args=["-c", LAUNCH], env=env)

    def args(self, **extra):
        return {
            "footage": str(self.footage),
            "project": str(self.project),
            "output": str(self.output),
            "range": RANGE,
            **extra,
        }

    def sleeper_pids(self):
        return [int(p.stem) for p in self.pids.glob("*.pid")]


@pytest.fixture
def bench(tmp_path):
    bench = Bench(tmp_path)
    before = listing(bench.footage)
    yield bench
    assert listing(bench.footage) == before


def drive(scenario):
    return asyncio.run(asyncio.wait_for(scenario, LIMIT))


async def call(client, name, **arguments):
    return await client.call_tool(name, arguments)


async def refusal(client, name, **arguments):
    result = await client.call_tool(name, arguments)
    assert result.is_error
    return result.content[0].text


async def wait_until(check, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = await check()
        if value:
            return value
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def finished(client, project):
    async def check():
        status = (await call(client, "status", project=str(project))).structured_content
        return status if not status["running"] and status["outcome"] else None

    return await wait_until(check)


async def held(client, bench):
    """Wait until the held export renders have started their sleepers."""
    await wait_until(lambda: asyncio.sleep(0, bool(bench.sleeper_pids())))


async def complete_run(client, bench, **extra):
    await call(client, "run", **bench.args(**extra))
    status = await finished(client, bench.project)
    assert status["outcome"]["state"] == "done", status["outcome"]
    return status


def cli_run(rig, monkeypatch, tmp_path, *extra):
    """The same arguments through `lapse run` with the same stand-ins; returns the MP4."""
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
    monkeypatch.delenv("LAPSE_FFMPEG", raising=False)

    def with_stand_ins(options, **kwargs):
        return headless.run_headless(
            options, reader=rig.reader, decoder=rig.decoder, runner=rig, **kwargs
        )

    monkeypatch.setattr(entry, "run_headless", with_stand_ins)
    output = tmp_path / "cli.mp4"
    code = entry.main(
        ["run", str(rig.footage), "--project", str(tmp_path / "cli-proj"), "-o", str(output)]
        + ["--range", "4,9", *extra]
    )
    assert code == 0
    return output


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_ac16_run_returns_at_once_progress_never_goes_back_mp4_equals_cli(
    bench, monkeypatch, tmp_path
):
    cli_mp4 = cli_run(Rig(bench.footage), monkeypatch, tmp_path)
    notes = []

    async def handler(message):
        notes.append(message)

    async def scenario():
        async with Client(bench.params(hold=True), message_handler=handler) as client:
            accepted = await client.call_tool("run", bench.args(), meta={"progress_token": "t1"})
            assert accepted.structured_content["accepted"] is True
            assert bench.hold.exists()
            now = (await call(client, "status", project=str(bench.project))).structured_content
            assert now["running"] is True
            assert not now["outcome"]
            assert not bench.output.exists()
            samples = []

            async def sample():
                status = (
                    await call(client, "status", project=str(bench.project))
                ).structured_content
                if status["progress"]:
                    p = status["progress"]
                    samples.append((p["step"], -1 if p["frame"] is None else p["frame"]))
                    samples.append(p["elapsed"])
                return status

            await held(client, bench)

            async def sampled():
                await sample()
                return bool(samples)

            await wait_until(sampled)
            bench.hold.unlink()
            while True:
                status = await sample()
                if not status["running"] and status["outcome"]:
                    return status, samples
                await asyncio.sleep(0.01)

    status, samples = drive(scenario())
    assert status["outcome"]["state"] == "done"
    assert status["progress"] is None
    pairs, elapsed = samples[0::2], samples[1::2]
    assert pairs and pairs == sorted(pairs)
    assert elapsed == sorted(elapsed)
    assert bench.output.is_file()
    assert sha(bench.output) == sha(cli_mp4)
    assert not any(isinstance(n, Exception) for n in notes)


def test_ac17_second_run_refused_reads_work_first_completes(bench):
    """WF-AC17."""

    async def scenario():
        async with Client(bench.params(hold=True)) as client:
            await call(client, "run", **bench.args())
            await held(client, bench)
            text = await refusal(client, "run", **bench.args(project=str(bench.tmp / "other")))
            assert str(bench.project) in text and "步骤 7" in text and "busy" in text
            assert not (bench.tmp / "other").exists()
            lock = json.loads((bench.project / LOCK_FILE).read_text(encoding="utf-8"))
            assert lock["opener"] == "mcp"
            status = (await call(client, "status", project=str(bench.project))).structured_content
            assert status["running"] and status["progress"]["step"] == 7
            scores = (await call(client, "scores", project=str(bench.project))).structured_content
            assert len(scores["before"]) == len(scores["after"]) == RANGE[1] - RANGE[0] + 1
            frame = await client.call_tool(
                "frame", {"project": str(bench.project), "index": 5, "stage": "preview"}
            )
            assert frame.content[0].type == "image"
            bench.hold.unlink()
            return await finished(client, bench.project)

    status = drive(scenario())
    assert status["outcome"]["state"] == "done"
    assert bench.output.is_file()
    assert not (bench.project / LOCK_FILE).exists()


def gone(pids):
    return [pid for pid in pids if process_alive(pid)] == []


def test_ac18_cancel_leaves_no_mp4_lock_or_process(bench):
    """WF-AC18: ended by `cancel`."""

    async def scenario():
        async with Client(bench.params(hold=True)) as client:
            assert (await call(client, "cancel", project=str(bench.project))).structured_content[
                "cancelled"
            ] is False
            await call(client, "run", **bench.args())
            await held(client, bench)
            result = (await call(client, "cancel", project=str(bench.project))).structured_content
            assert result["cancelled"] is True and result["outcome"]["state"] == "cancelled"
            assert not (bench.project / LOCK_FILE).exists()
            status = (await call(client, "status", project=str(bench.project))).structured_content
            assert not status["running"] and status["outcome"]["state"] == "cancelled"

    drive(scenario())
    assert not bench.output.exists()
    assert list((bench.project / "preview").glob("*.jpg"))
    assert bench.sleeper_pids() and gone(bench.sleeper_pids())


def test_ac18_closing_the_client_cancels_the_run(bench):
    """WF-AC18: ended by closing the client."""

    async def scenario():
        async with Client(bench.params(hold=True)) as client:
            await call(client, "run", **bench.args())
            await held(client, bench)
            lock = json.loads((bench.project / LOCK_FILE).read_text(encoding="utf-8"))
            return lock["pid"]

    server_pid = drive(scenario())
    assert not bench.output.exists()
    assert not (bench.project / LOCK_FILE).exists()
    assert bench.sleeper_pids() and gone(bench.sleeper_pids())
    assert gone([server_pid])


def test_ac6_refusals_carry_cli_codes_and_leave_no_lock(bench):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:

        async def scenario():
            async with Client(bench.params()) as client:
                text = await refusal(client, "run", **bench.args(from_step=5, to_step=2))
                assert "bad_args" in text
                text = await refusal(client, "run", **bench.args(from_step=2, range=[4, 9]))
                assert "bad_args" in text and "--range" in text
                text = await refusal(client, "run", **bench.args(to_step=4, deflicker="on"))
                assert "bad_args" in text and "--deflicker" in text
                text = await refusal(client, "run", **bench.args(fps=60))
                assert "bad_args" in text
                text = await refusal(client, "run", **bench.args(from_step=5, range=None))
                assert "not_run" in text
                await complete_run(client, bench)
                await complete_run(client, bench, to_step=4, level=10)
                text = await refusal(client, "run", **bench.args(from_step=7, range=None))
                assert "stale_step" in text
                assert not (bench.project / LOCK_FILE).exists()
                held_by = {"pid": other.pid, "opener": "ui"}
                (bench.project / LOCK_FILE).write_text(json.dumps(held_by), encoding="utf-8")
                text = await refusal(client, "run", **bench.args(range=None))
                assert "locked" in text and str(other.pid) in text
                assert (
                    json.loads((bench.project / LOCK_FILE).read_text(encoding="utf-8")) == held_by
                )

        drive(scenario())
    finally:
        other.kill()
        other.wait()


def big_jpeg(path, size):
    Image.fromarray(np.full((size[1], size[0], 3), 90, np.uint8), "RGB").save(path, quality=90)


def decode(result):
    import base64

    content = result.content[0]
    assert content.mime_type == "image/jpeg"
    image = Image.open(io.BytesIO(base64.b64decode(content.data)))
    image.load()
    assert image.format == "JPEG"
    return image


def test_ac19_frame_stages_and_scores_with_deflicker(bench):
    """WF-AC19."""

    async def scenario():
        async with Client(bench.params()) as client:
            await complete_run(client, bench, deflicker="on")
            project = str(bench.project)
            scores = (await call(client, "scores", project=project)).structured_content
            count = RANGE[1] - RANGE[0] + 1
            assert scores["frames"] == list(range(RANGE[0], RANGE[1] + 1))
            assert len(scores["before"]) == len(scores["after"]) == count
            assert scores["deflicker_ran"] is True
            sizes = {}
            for stage in ("preview", "deflickered", "final"):
                shown = await client.call_tool(
                    "frame", {"project": project, "index": 5, "stage": stage}
                )
                sizes[stage] = decode(shown).size
            assert sizes["preview"] == (96, 64) == sizes["deflickered"]
            assert sizes["final"][0] >= 96
            big_jpeg(bench.project / "preview" / "DSC0005.jpg", (1500, 1000))
            big_jpeg(bench.project / "render" / "lut" / "DSC0005.jpg", (800, 1200))
            big = decode(
                await client.call_tool(
                    "frame", {"project": project, "index": 5, "stage": "preview"}
                )
            )
            assert big.size == (960, 640)
            big = decode(
                await client.call_tool(
                    "frame", {"project": project, "index": 5, "stage": "deflickered"}
                )
            )
            assert max(big.size) == 960
            big = decode(
                await client.call_tool("frame", {"project": project, "index": 5, "stage": "final"})
            )
            assert big.size == (640, 960)
            for index, stage in ((99, "preview"), (5, "nonsense")):
                assert "bad_args" in await refusal(
                    client, "frame", project=project, index=index, stage=stage
                )
            (bench.project / "preview" / "DSC0006.jpg").unlink()
            assert await refusal(client, "frame", project=project, index=6, stage="preview")

    drive(scenario())


def test_ac19_scores_without_deflicker_and_without_previews(bench):
    """WF-AC19: the two curves without a deflicker run."""

    async def scenario():
        async with Client(bench.params()) as client:
            assert await refusal(client, "scores", project=str(bench.project))
            await complete_run(client, bench)
            scores = (await call(client, "scores", project=str(bench.project))).structured_content
            assert scores["deflicker_ran"] is False
            assert scores["before"] == scores["after"] and len(scores["before"]) == 6
            assert "not_run" in await refusal(
                client, "frame", project=str(bench.project), index=5, stage="deflickered"
            )
            before = listing(bench.project)
            await call(client, "scores", project=str(bench.project))
            await client.call_tool(
                "frame", {"project": str(bench.project), "index": 5, "stage": "final"}
            )
            assert listing(bench.project) == before

    drive(scenario())


def test_ac9_idle_status_equals_cli_json_and_changes_nothing(bench, capsys):
    async def scenario():
        async with Client(bench.params()) as client:
            await complete_run(client, bench)
            before = listing(bench.project)
            status = (await call(client, "status", project=str(bench.project))).structured_content
            assert listing(bench.project) == before
            return status

    status = drive(scenario())
    capsys.readouterr()
    assert entry.main(["status", str(bench.project), "--json"]) == 0
    cli = json.loads(capsys.readouterr().out)
    for key in ("steps", "clip_range", "keyframes", "output"):
        assert status[key] == cli[key]
    assert status["running"] is False and status["progress"] is None


def test_server_streams_are_utf8_under_a_legacy_io_encoding():
    text = "素材目录不存在"
    code = (
        f"import sys; sys.path.insert(0, {str(ROOT)!r});"
        " from lapse.mcp_server import _use_utf8_streams; _use_utf8_streams();"
        f" print({text!r}, file=sys.stderr)"
    )
    env = {**os.environ, "PYTHONIOENCODING": "gbk", "PYTHONUTF8": "0"}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, check=True)
    assert not text.isascii()
    assert done.stderr.decode("utf-8").strip() == text
    assert done.stderr == (text + os.linesep).encode("utf-8")


def test_ac7_stdout_is_only_json_rpc_during_a_full_run(bench):
    env = {**os.environ, **bench.params().env}
    child = subprocess.Popen(
        [sys.executable, "-c", LAUNCH],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=env,
    )
    watchdog = threading.Timer(LIMIT, child.kill)
    watchdog.start()
    lines = []

    def send(message):
        child.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())
        child.stdin.flush()

    def read_until(request_id):
        while True:
            line = child.stdout.readline()
            assert line, "the server closed stdout"
            lines.append(line)
            message = json.loads(line)
            if message.get("id") == request_id:
                return message

    try:
        send(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "t", "version": "1"},
                },
            }
        )
        read_until(1)
        send({"method": "notifications/initialized"})
        send(
            {
                "id": 2,
                "method": "tools/call",
                "params": {"name": "run", "arguments": bench.args(), "_meta": {"progressToken": 7}},
            }
        )
        assert read_until(2)["result"]["structuredContent"]["accepted"] is True
        request = 3
        while True:
            send(
                {
                    "id": request,
                    "method": "tools/call",
                    "params": {"name": "status", "arguments": {"project": str(bench.project)}},
                }
            )
            status = read_until(request)["result"]["structuredContent"]
            request += 1
            if not status["running"] and status["outcome"]:
                break
            time.sleep(0.02)
        assert status["outcome"]["state"] == "done"
        child.stdin.close()
        assert child.wait(30) == 0
        lines += child.stdout.read().splitlines()
    finally:
        watchdog.cancel()
        child.kill()
        child.wait()
        child.stdout.close()
    assert all(isinstance(json.loads(line), dict) for line in lines)


def test_ac8_lapse_run_and_status_do_not_import_mcp(tmp_path):
    code = (
        "import sys, lapse, lapse.__main__ as m\n"
        "assert 'mcp' not in sys.modules\n"
        f"assert m.main(['status', {str(tmp_path / 'none')!r}]) == 2\n"
        f"assert m.main(['run', {str(tmp_path)!r}, '--project', {str(tmp_path / 'p')!r},"
        f" '-o', {str(tmp_path / 'o.mp4')!r}, '--from', '5', '--to', '2']) == 2\n"
        "assert 'mcp' not in sys.modules\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr


def test_ac10_new_code_passes_the_guard_source_scan():
    for name in ("mcp_server.py", "preview.py", "headless.py"):
        source = (ROOT / "lapse" / name).read_text(encoding="utf-8")
        assert scan_source(source, name) == []
    assert "subprocess" not in (ROOT / "lapse" / "mcp_server.py").read_text(encoding="utf-8")


def test_encode_jpeg_is_in_memory_and_needs_no_guard_init():
    guard.reset()
    data = guard.encode_jpeg(Image.new("RGB", (8, 8), (10, 20, 30)))
    assert Image.open(io.BytesIO(data)).format == "JPEG"


def test_stored_luts_give_the_scores_fit_and_recheck_returns(tmp_path):
    from lapse.core.transition_frames import FrameResult
    from lapse.preview import fit_and_recheck, score_with_stored_luts

    guard.init([tmp_path / "footage"])
    (tmp_path / "preview").mkdir()
    frames = []
    for i in range(6):
        frames.append(FrameResult(i, f"DSC{i:04d}.ARW", 0.0, 0.0, {}, False))
        gray = np.full((16, 24, 3), 100 + 20 * (i % 2), np.uint8)
        Image.fromarray(gray, "RGB").save(tmp_path / "preview" / f"DSC{i:04d}.jpg")
    luts = tmp_path / "deflicker"
    after = fit_and_recheck(tmp_path, frames, luts)
    assert np.array_equal(score_with_stored_luts(tmp_path, frames, luts), after)


@pytest.mark.parametrize("untimed", [None, "7"])
def test_seq_ac27_status_says_how_the_photos_are_sorted(bench, untimed):
    """SEQ-R1: `sort_basis` and `missing_metadata` while the run goes on and after it."""
    expected = ("capture_time", 0) if untimed is None else ("filename", 1)

    def sorting(status):
        return status["sort_basis"], status["missing_metadata"]

    async def scenario():
        params = bench.params(hold=True)
        params.env["RIG_NO_TIME"] = untimed or ""
        async with Client(params) as client:
            await call(client, "run", **bench.args())
            await held(client, bench)
            during = (await call(client, "status", project=str(bench.project))).structured_content
            assert during["running"] and sorting(during) == expected
            bench.hold.unlink()
            status = await finished(client, bench.project)
            assert sorting(status) == sorting(status["outcome"]["summary"]) == expected

    drive(scenario())
