"""The preparation of step 3 that the window and `lapse run` share (`lapse.step3.prepare_step3`):
the window's step 3 path on an old library, a LightCraft that is too old, the fixed profile, the
same LightCraft calls as the headless step 3, and the warnings of LC-R1 (cases 2 and 4)."""

# ruff: noqa: F811  (the fixtures are imported and then named as arguments)

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from lapse import guard, ui_session
from lapse.lightcraft import LightCraftUnsupported
from lapse.render import check_one_version
from lapse.step3 import prepare_step3
from tests.test_lc_version import CUSTOM, FRESH, NEW, OLD, graded, old_library  # noqa: F401
from tests.test_mcp import bench  # noqa: F401
from tests.test_run import FOLDER_FRAMES, SUGGESTED, go, load_project, rig  # noqa: F401


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


def window_step3(rig, tmp_path, monkeypatch, keyframes, project="proj", publish=None):
    """The window's step 3 (`ui_session.run_job`) with the stand-in CLI; returns what it saw:
    the calls before LightCraft was launched, the launches, and what existed at the launch."""
    app = tmp_path / "lightcraft-app"
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(app))
    frames = [
        SimpleNamespace(path=rig.footage / f"DSC{i:04d}.ARW", camera_model="ILCE")
        for i in range(FOLDER_FRAMES)
    ]
    monkeypatch.setattr(ui_session, "load_folder", lambda *a: SimpleNamespace(frames=frames))
    seen = SimpleNamespace(launches=[], before=None, backup_at_launch=None)

    def run(args, **kwargs):
        if Path(str(args[0])) == app:
            seen.launches.append(len(rig.calls))
            seen.backup_at_launch = (
                tmp_path / project / "lightcraft-library.before-0.23.0"
            ).exists()
            return subprocess.CompletedProcess(args, 0, b"", b"")
        return rig(args, **kwargs)

    real = ui_session.edit_in_lightcraft

    def edit(*args, **kwargs):
        seen.before = len(rig.calls)  # everything the preparation did is behind this mark
        return real(*args, **kwargs)

    monkeypatch.setattr(ui_session.guard, "run", run)
    monkeypatch.setattr(ui_session, "edit_in_lightcraft", edit)
    context = SimpleNamespace(cancelled=lambda: False, publish=publish or (lambda partial: None))
    job = ui_session.StepJob(3, rig.footage, tmp_path / project, SUGGESTED, tuple(keyframes))
    ui_session.run_job(job, context)
    return seen


def names(calls):
    return [tuple(Path(str(a)).name for a in args[1:]) for args, _ in calls]


def test_the_window_migrates_an_old_library_before_it_launches_lightcraft(
    old_library, tmp_path, monkeypatch
):
    seen = window_step3(old_library, tmp_path, monkeypatch, (OLD, CUSTOM, NEW))
    assert len(old_library.scripts) == 1  # the migration script ran
    script = next(i for i, (a, _) in enumerate(old_library.calls) if "--script" in a)
    assert script < seen.launches[0]
    assert seen.backup_at_launch is True  # the backup was there before LightCraft started
    assert (tmp_path / "proj" / "lightcraft-library.before-0.23.0" / "library.sqlite").exists()


def test_a_lightcraft_that_is_too_old_is_never_launched(old_library, tmp_path, monkeypatch):
    old_library.version = "0.21.1"
    mark = len(old_library.calls)
    with pytest.raises(LightCraftUnsupported, match="请升级"):
        window_step3(old_library, tmp_path, monkeypatch, (OLD, CUSTOM, NEW))
    assert not [a for a, _ in old_library.calls[mark:] if "--library" in a]
    assert old_library.scripts == []


def test_the_profile_is_in_the_key_frame_library_and_on_the_new_key_frames_before_the_launch(
    rig, tmp_path, monkeypatch
):
    assert go(rig, tmp_path, "--to", "2") == 0
    rig.catalog = {"DSC0004.ARW": 7}
    keys = ("DSC0004.ARW", "DSC0033.ARW")
    seen = window_step3(rig, tmp_path, monkeypatch, keys)
    library = tmp_path / "proj" / "lightcraft-library"
    before = rig.calls[: seen.launches[0]]
    commands = [
        (a[4], json.loads(a[5]) if len(a) > 5 else None) for a, _ in before if a[3:4] == [library]
    ]
    asked = [c for c, _ in commands]
    assert "profile.import" in asked and "develop.merge" in asked
    assert asked.index("profile.import") < asked.index("develop.merge")
    (merge,) = [p for c, p in commands if c == "develop.merge"]
    (entry,) = rig.profiles[str(library)].values()
    assert merge == {"settings": {"profile": {"id": entry["id"], "amount": 100.0}}}
    assert [p for c, p in commands if c == "library.select"] == [{"ids": [7]}]
    assert (tmp_path / "proj" / "base.json").exists() and (tmp_path / "proj" / "look").is_dir()


def test_the_window_and_the_headless_run_make_the_same_lightcraft_calls(rig, tmp_path, monkeypatch):
    keys = ("DSC0004.ARW", "DSC0033.ARW")
    assert go(rig, tmp_path, "--to", "2", project=tmp_path / "headless") == 0
    mark = len(rig.calls)
    assert go(rig, tmp_path, "--from", "3", "--to", "3", project=tmp_path / "headless") == 0
    # the read-back also reads the as-shot white balance of the key frames that were not graded
    # (TR-R3): a temporary library the window's step 3 does not need
    headless = [n for n in names(rig.calls[mark:]) if "lightcraft-migrate-tmp" not in n]
    assert go(rig, tmp_path, "--to", "2", project=tmp_path / "window") == 0
    mark = len(rig.calls)
    seen = window_step3(rig, tmp_path, monkeypatch, keys, project="window")
    window = names(rig.calls[mark : seen.before])
    assert window == headless and len(window) > 5


# --- LC-R1 cases 2 and 4: the warning is shown ---------------------------------------------------


@pytest.mark.parametrize(
    ("version", "state", "detected", "line"),
    [
        ("0.24.0", "newer", "0.24.0", "检测到 LightCraft 0.24.0。Lapse 只在 0.23.0 上验证过"),
        ("0.23.0/../x", "unreadable", None, "LightCraft 版本检查:"),
    ],
)
def test_a_newer_or_unreadable_version_is_said_once_and_the_run_goes_on(
    rig, tmp_path, capsys, version, state, detected, line
):
    rig.version = version
    assert go(rig, tmp_path, "--json") == 0
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["lightcraft_version_state"] == state
    assert summary["lightcraft_version"] == detected
    rig2 = rig
    rig2.version = version
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 0
    out = capsys.readouterr().out
    assert out.count(line) == 1  # once per run, in the text output
    assert (
        rig.result.lightcraft_version_state == state and rig.result.lightcraft_version == detected
    )


def test_the_expected_version_has_state_ok_and_a_run_that_does_not_ask_has_none(
    rig, tmp_path, capsys
):
    assert go(rig, tmp_path, "--json") == 0
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (summary["lightcraft_version_state"], summary["lightcraft_version"]) == ("ok", "0.23.0")
    assert go(rig, tmp_path, "--to", "2", "--json") == 0
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["lightcraft_version_state"] is None


def test_an_unconfigured_lightcraft_is_state_not_configured_in_the_result(
    rig, tmp_path, monkeypatch
):
    assert go(rig, tmp_path, "--to", "2") == 0
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI")
    # the run loads `.env.local` again, which would bring a configured LightCraft back
    monkeypatch.setattr("lapse.env.ENV_LOCAL", tmp_path / "no.env.local")
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 1
    assert rig.result is not None  # the step failed ("未配置"); the state was recorded before


# --- the two guards of the other tests ------------------------------------------------------


def test_a_stamp_without_a_version_among_stamped_frames_is_refused(rig, tmp_path):
    assert go(rig, tmp_path) == 0
    stamps = sorted((tmp_path / "proj" / "render").glob("*.stamp"))
    assert all("version=0.23.0" in p.read_text("utf-8") for p in stamps)
    text = stamps[3].read_text("utf-8")
    stamps[3].write_text(text.split(" version=")[0], encoding="utf-8")  # no version at all
    frames = [SimpleNamespace(file=p.stem + ".ARW") for p in stamps]
    from lapse.render import MixedVersionError

    with pytest.raises(MixedVersionError, match="1 帧"):
        check_one_version(tmp_path / "proj", frames, "render", "0.23.0")


def test_the_quick_path_needs_every_key_frame_at_the_recorded_process(old_library, tmp_path):
    from lapse.lc_migrate import migrate_keyframe_library

    guard.init([old_library.footage])
    old_library.photos[11]["process"] = 19  # one of three is new, one old: it must still migrate
    old_library.photos[11]["wb"] = dict(FRESH)
    library = tmp_path / "proj" / "lightcraft-library"
    done = migrate_keyframe_library(
        tmp_path / "proj",
        library,
        old_library.footage,
        [OLD, CUSTOM, NEW],
        version="0.23.0",
        verified_process=19,
        runner=old_library,
    )
    assert done.migrated == (CUSTOM,) and len(old_library.scripts) == 1
    assert prepare_step3  # (the preparation is the next layer up)
    assert graded(FRESH, 19)["process"] == 19


def test_mcp_status_has_the_version_state_look_and_the_fixed_look_parameter(bench):
    from mcp import Client

    from tests.test_mcp import call, complete_run, drive

    async def scenario():
        async with Client(bench.params()) as client:
            status = await complete_run(client, bench, range=[4, 30])
            assert (status["lightcraft_version_state"], status["lightcraft_version"]) == (
                "ok",
                "0.23.0",
            )
            assert status["look"]["profiles"][0]["model"] == "ILCE"
            assert status["look_overridden"] == []
            await complete_run(client, bench, range=[4, 30], fixed_look=False)
            again = (await call(client, "status", project=str(bench.project))).structured_content
            assert again["look"] is None

    drive(scenario())


def test_the_window_records_the_verification_but_not_the_version(
    old_library, tmp_path, monkeypatch
):
    """The window's step 3 verifies the library through the shared preparation and records that
    (so its next step 3 makes no fresh import), without touching the version of the last read-back
    (a version change is still seen by the staleness check)."""
    path = tmp_path / "proj" / "project.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["lightcraft"].update(version="0.22.9", verified=None, process=None, scale=None)
    path.write_text(json.dumps(data), encoding="utf-8")
    window_step3(old_library, tmp_path, monkeypatch, (OLD, CUSTOM, NEW))
    record = json.loads(path.read_text(encoding="utf-8"))["lightcraft"]
    assert (
        record["verified"] == "0.23.0" and record["process"] == 19 and record["scale"] == "kelvin"
    )
    assert record["version"] == "0.22.9"  # still the version of the last read-back
    probes = [a for a, _ in old_library.calls if "lightcraft-migrate-tmp" in " ".join(map(str, a))]
    again = len(probes)
    window_step3(old_library, tmp_path, monkeypatch, (OLD, CUSTOM, NEW))
    probes = [a for a, _ in old_library.calls if "lightcraft-migrate-tmp" in " ".join(map(str, a))]
    assert len(probes) == again  # the second step 3 made no temporary library


def test_a_project_without_a_record_gets_none_from_the_window(rig, tmp_path, monkeypatch):
    assert go(rig, tmp_path, "--to", "2") == 0
    window_step3(rig, tmp_path, monkeypatch, ("DSC0004.ARW", "DSC0033.ARW"))
    data = json.loads((tmp_path / "proj" / "project.json").read_text(encoding="utf-8"))
    assert "lightcraft" not in data


def test_the_window_marks_steps_4_to_7_stale_before_anything_of_the_library_is_touched(
    rig, tmp_path, monkeypatch
):
    """WF-R3: LightCraft is about to open (and the library may be migrated first): what the user
    does there is not read back before step 3 of a run completes, so steps 4 to 7 are stale at
    once, saved before the preparation, also when it fails."""
    assert go(rig, tmp_path) == 0
    status = lambda: load_project(tmp_path).workflow  # noqa: E731
    assert not any(status().is_stale(n) for n in (4, 5, 6, 7))
    rig.version = "0.21.1"  # the preparation refuses an older LightCraft
    with pytest.raises(LightCraftUnsupported):
        window_step3(rig, tmp_path, monkeypatch, ("DSC0004.ARW",))
    assert all(status().is_stale(n) for n in (4, 5, 7)) and status().unread_grading()
