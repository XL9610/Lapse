"""WF-AC22: a run from step 1 on changed photos says what the reconcile changed (text line,
`--json` summary `photos_changed`, MCP `status`)."""

import json
from pathlib import Path

from test_mcp import bench, call, complete_run, drive  # noqa: F401
from test_reconcile import COUNT, _reset_guard, add, decoder, footage, reader, run  # noqa: F401

from lapse import headless, mcp_server, ui_session
from lapse.core.frames import load_folder
from lapse.project import open_project
from lapse.sequence_cache import compare_cache

LINE = "照片有变化："


def lines_with(text):
    return [line for line in text.splitlines() if line.startswith(LINE)]


def changed_photos(tmp_path, footage):  # noqa: F811
    """Run through step 2, then add 2 photos and delete a key frame's photo; the removed name and
    the notice text the UI's reconcile gives for the same photos."""
    assert run(tmp_path, footage, "--to", "2") == 0
    project = open_project(tmp_path / "proj").project
    assert project.keyframes
    gone = next(iter(project.keyframes))
    (footage / gone).unlink()
    add(footage)
    (footage / f"DSC{COUNT + 1:04d}.ARW").write_bytes(b"raw newer")
    frames = load_folder(footage, reader).frames
    diff = compare_cache(tmp_path / "proj", [f.path for f in frames])
    notice = ui_session.reconcile_project(project, frames, diff)
    return gone, notice["text"]


def test_text_line_and_json_summary_carry_the_notice_text(tmp_path, footage, capsys):  # noqa: F811
    gone, expected = changed_photos(tmp_path, footage)
    assert "多了 2 张" in expected and "少了 1 张" in expected and gone in expected
    capsys.readouterr()

    assert run(tmp_path, footage, "--to", "2") == 0
    out = capsys.readouterr().out
    assert lines_with(out) == [LINE + expected]
    assert out.index("步骤 1/7") < out.index(LINE) < out.index("步骤 2/7")

    # the UI's load now sees no change and the steps are as `lapse status` shows
    frames = load_folder(footage, reader).frames
    diff = compare_cache(tmp_path / "proj", [f.path for f in frames])
    assert not (diff.baseline and diff.changed)


def test_json_summary_equals_the_ui_notice_text(tmp_path, footage, capsys):  # noqa: F811
    _, expected = changed_photos(tmp_path, footage)
    capsys.readouterr()
    assert run(tmp_path, footage, "--to", "2", "--json") == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert events[-1]["event"] == "summary"
    assert events[-1]["photos_changed"] == expected
    assert [e for e in events if e["event"] not in ("start", "done", "summary")] == []


def test_unchanged_photos_print_no_line_and_the_key_is_null(tmp_path, footage, capsys):  # noqa: F811
    assert run(tmp_path, footage, "--to", "2") == 0
    capsys.readouterr()
    assert run(tmp_path, footage, "--to", "2") == 0
    assert LINE not in capsys.readouterr().out
    assert run(tmp_path, footage, "--to", "2", "--json") == 0
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert "photos_changed" in summary and summary["photos_changed"] is None


def test_from_step_3_on_changed_photos_still_refuses(tmp_path, footage, capsys):  # noqa: F811
    changed_photos(tmp_path, footage)
    capsys.readouterr()
    assert run(tmp_path, footage, "--from", "3") == 2
    assert LINE not in capsys.readouterr().out


def test_mcp_status_after_a_run_on_changed_photos(bench):  # noqa: F811
    from mcp import Client

    async def scenario():
        async with Client(bench.params()) as client:
            status = await complete_run(client, bench)
            assert status["photos_changed"] is None
            assert status["outcome"]["summary"]["photos_changed"] is None
            (bench.footage / "DSC0002.ARW").rename(bench.tmp / "kept.ARW")
            (bench.footage / "DSC9998.ARW").write_bytes(b"raw new")
            status = await complete_run(client, bench)
            text = status["photos_changed"]
            assert text and "少了 1 张" in text
            assert status["outcome"]["summary"]["photos_changed"] == text
            assert (await call(client, "status", project=str(bench.project))).structured_content[
                "photos_changed"
            ] == text
            (bench.footage / "DSC9998.ARW").unlink()
            (bench.tmp / "kept.ARW").rename(bench.footage / "DSC0002.ARW")

    drive(scenario())


def test_the_active_run_holds_the_text_while_it_runs(tmp_path, monkeypatch):
    seen = {}

    def fake(options, **kwargs):
        kwargs["on_photos_changed"]("文字")
        seen["during"] = active.photos_changed
        kwargs["emit"]({"event": "summary", "photos_changed": "文字"})

    monkeypatch.setattr(mcp_server, "run_headless", fake)
    monkeypatch.setattr(mcp_server, "release", lambda folder: None)
    state = mcp_server._State()
    active = state.active = mcp_server._Active(Path(tmp_path))
    options = headless.RunOptions(footage=tmp_path, project=tmp_path, output=tmp_path / "x.mp4")
    mcp_server._work(state, active, options, (None, None, None), (None, None, None))
    assert seen["during"] == "文字"
    assert state.last["summary"]["photos_changed"] == "文字"
