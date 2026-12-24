"""LC-AC33 to LC-AC36 for the fixed camera profile (spec 12 LC-R17, LC-R18 items 1 to 3, LC-R20,
LC-R21): the generation, when it is made again, its use in the renders and on the key frames, with
the stand-in CLI of `test_run` (it answers `render` for the fit and the DNG, `calibrate`,
`profile.import` and `profiles.camera`)."""

# ruff: noqa: F811  (the `rig` fixture is imported and then named as an argument)

import copy
import json

import pytest

from lapse import guard
from lapse.dng import HUE_SAT_TAGS, PROFILE_NAME, PROFILE_TONE_CURVE, read_tags
from lapse.fixed_look import (
    LookError,
    choose_reference,
    frames_by_model,
    generate_look,
    keyframe_applier,
    look_check,
    look_staleness,
    pick_probes,
    pick_samples,
    read_look,
)
from lapse.lightcraft import ImportResult
from lapse.look_stderr import LookLine
from tests.lc_libraries import dng_tags, fit_line
from tests.test_run import BASE, SUGGESTED, go, load_project, relative, rig  # noqa: F401

FIRST, LAST = SUGGESTED
FRAMES = LAST - FIRST + 1
MODEL = "ILCE"


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


def look_of(tmp_path):
    return tmp_path / "proj" / "look"


# --- the pure choices ------------------------------------------------------------------------


def test_samples_are_thirty_spread_evenly_and_every_third_is_a_probe():
    items = [(i, f"F{i}") for i in range(300)]
    samples = pick_samples(items)
    assert len(samples) == 30 and samples[0] == items[0] and samples[-1] == items[-1]
    steps = [b[0] - a[0] for a, b in zip(samples, samples[1:], strict=False)]
    assert max(steps) - min(steps) <= 1
    assert pick_probes(samples) == samples[::3] and len(pick_probes(samples)) == 10
    assert pick_samples(items[:12]) == items[:12]  # fewer than thirty: all of them
    assert len({name for _, name in pick_samples(items[:31])}) == len(pick_samples(items[:31]))


def line(complete=True):
    values = {
        "matrix": ((1.0, 0.0, 0.0),) * 3,
        "knots": ((0.1, 0.1),),
        "chroma": (),
        "hue_sat_table": True,
        "profile_available": False,
        "dro_replaced": False,
    }
    return LookLine(**values, partial=not complete)


def test_the_reference_is_the_probe_nearest_the_middle_with_a_complete_fit():
    probes = [(p, f"P{p}") for p in (0, 10, 20, 30, 40)]
    fits = {name: [line()] for _, name in probes}
    assert choose_reference(probes, fits, 0, 40) == (20, "P20")
    fits["P20"] = [line(complete=False)]  # partial: the next nearest, the lower position first
    assert choose_reference(probes, fits, 0, 40) == (10, "P10")
    fits["P10"] = []  # no fit line at all
    assert choose_reference(probes, fits, 0, 40) == (30, "P30")
    assert choose_reference(probes, {name: [] for _, name in probes}, 0, 40) is None


def test_frames_are_grouped_by_camera_model_and_an_unreadable_model_is_named():
    names = [f"F{i}.ARW" for i in range(6)]
    models = ["A", "B", "A", "B", "A", "B"]
    assert frames_by_model(names, models, 1, 4) == {
        "B": [(1, "F1.ARW"), (3, "F3.ARW")],
        "A": [(2, "F2.ARW"), (4, "F4.ARW")],
    }
    with pytest.raises(LookError, match=r"F2\.ARW.*--no-fixed-look"):
        frames_by_model(names, ["A", "A", None, "A", "A", "A"], 0, 5)


# --- LC-AC33: the generation -----------------------------------------------------------------


def test_one_model_not_built_in_is_calibrated_and_every_work_file_is_gone(rig, tmp_path):
    assert go(rig, tmp_path) == 0
    record = read_look(tmp_path / "proj")
    (profile,) = record.profiles
    assert (profile.model, profile.source, record.version) == (MODEL, "calibrated", "0.23.0")
    files = sorted(p.name for p in look_of(tmp_path).iterdir())
    assert files == sorted([profile.file, "look.json"])
    import hashlib

    data = (look_of(tmp_path) / profile.file).read_bytes()
    assert hashlib.sha256(data).hexdigest() == profile.sha256
    assert profile.file == f"lapse-{profile.file[6:18]}.dcp"
    with (look_of(tmp_path) / profile.file).open("rb") as handle:
        tags = read_tags(handle)
    assert tags[PROFILE_NAME].values()[0].startswith(f"Lapse {MODEL} ")
    # calibrate got the 30 evenly spread files of the clip range, nothing else
    (names,) = rig.look_programs.calibrations
    assert names == [f"DSC{i:04d}.ARW" for i in range(FIRST, LAST + 1)]
    assert len(profile.samples) == 30 and profile.curves == 10
    # first the probes with an empty profile folder, then the DNG and the probes with calibrate's
    renders = rig.look_programs.renders
    plain = [r for r in renders if r["env"].get("LIGHTCRAFT_CAMERA_PROFILES", "").endswith("empty")]
    assert len(plain) == 10 and all(r["env"]["LIGHTCRAFT_PROFILE"] == "1" for r in plain)
    (dng,) = [r for r in renders if r["out"].suffix == ".dng"]
    assert (
        dng["file"] == profile.reference
        and "calibrated" in dng["env"]["LIGHTCRAFT_CAMERA_PROFILES"]
    )
    assert not (tmp_path / "proj" / "cache" / "look").exists()  # probes, DNG, calibrate output
    # every program output is inside the project folder (the rig fixture checks the photo folder)
    assert all(str(r["out"]).startswith(str(tmp_path / "proj")) for r in renders)


def test_a_model_with_a_built_in_profile_is_not_calibrated(rig, tmp_path):
    rig.look_programs.builtin = True
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.source == "builtin" and rig.look_programs.calibrations == []
    (dng,) = [r for r in rig.look_programs.renders if r["out"].suffix == ".dng"]
    assert dng["env"]["LIGHTCRAFT_CAMERA_PROFILES"].endswith("empty")


def test_a_probe_with_a_refused_attempt_is_still_the_reference(rig, tmp_path):
    rig.look_programs.refused = {"DSC0019.ARW"}  # the probe nearest the middle of 4 to 33
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.reference == "DSC0019.ARW"  # `refused` is one attempt, a complete fit follows


def test_a_partial_middle_probe_gives_way_to_the_next_nearest(rig, tmp_path):
    rig.look_programs.partial = {"DSC0019.ARW"}
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.reference == "DSC0016.ARW"
    (dng,) = [r for r in rig.look_programs.renders if r["out"].suffix == ".dng"]
    assert dng["file"] == "DSC0016.ARW"


ALL_FILES = {f"DSC{i:04d}.ARW" for i in range(0, 100)}


def renders_in_order(rig):
    """What each render of the generation was: the plain probes, the DNG, the probes with the
    merged colours."""
    kinds = []
    for r in rig.look_programs.renders:
        if r["out"].suffix == ".dng":
            kinds.append("dng")
        else:
            kinds.append(
                "plain" if r["env"]["LIGHTCRAFT_CAMERA_PROFILES"].endswith("empty") else "merged"
            )
    return kinds


def test_every_probe_partial_alone_but_complete_under_the_merged_colours_gives_a_reference(
    rig, tmp_path
):
    rig.look_programs.partial_plain = ALL_FILES
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.source == "calibrated"
    assert profile.reference == "DSC0019.ARW"  # the probe nearest the middle, as with a fit alone
    assert profile.curves == 10
    kinds = renders_in_order(rig)
    # the number of probe runs does not grow: 10 plain, 10 merged, one DNG (rendered last of the
    # three groups only because the reference comes from the merged probes)
    assert sorted(kinds) == ["dng"] + ["merged"] * 10 + ["plain"] * 10
    assert kinds.index("dng") > max(i for i, k in enumerate(kinds) if k == "merged")
    (dng,) = [r for r in rig.look_programs.renders if r["out"].suffix == ".dng"]
    assert dng["file"] == "DSC0019.ARW" and "calibrated" in dng["env"]["LIGHTCRAFT_CAMERA_PROFILES"]


def test_the_reference_of_the_merged_colours_is_the_nearest_complete_one_of_them(rig, tmp_path):
    rig.look_programs.partial_plain = ALL_FILES
    rig.look_programs.partial = {"DSC0019.ARW"}  # partial under the merged colours too
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.reference == "DSC0016.ARW"


@pytest.mark.parametrize("calibrates", [True, False])
def test_without_any_fit_line_the_error_is_the_old_one(rig, tmp_path, capsys, calibrates):
    """No complete fit anywhere used to be this error; now it is only when no probe has a fit line
    at all (no embedded JPEG), with or without a `calibrate` file."""
    programs = rig.look_programs
    programs.without_jpeg = ALL_FILES
    programs.calibrated_models = None if calibrates else set()
    assert go(rig, tmp_path) == 1
    err = capsys.readouterr().err
    assert MODEL in err and "没有一张拟合完整" in err
    assert not (tmp_path / "proj" / "look").exists()
    assert not any(r["out"].suffix == ".dng" for r in programs.renders)


def test_a_reference_found_from_the_start_is_chosen_before_calibrate_as_ever(rig, tmp_path):
    rig.look_programs.partial_plain = {"DSC0019.ARW"}
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.reference == "DSC0016.ARW"
    kinds = renders_in_order(rig)
    assert kinds.index("dng") < min(i for i, k in enumerate(kinds) if k == "merged")


# --- photos too dark for any complete fit (LC-R17 item 8) ----------------------------------------


def dark(rig, how):
    """Every probe partial, its DNG without the hue/sat map, and the way the colours go."""
    programs = rig.look_programs
    programs.partial = ALL_FILES
    programs.map_only_if_complete = True
    if how == "no_calibration":
        programs.calibrated_models = set()  # `calibrate` exits 1 and writes nothing
    elif how == "builtin":
        programs.builtin = True


@pytest.mark.parametrize("how", ["no_calibration", "builtin", "calibrated"])
def test_photos_too_dark_for_a_complete_fit_use_one_partial_photo_and_say_so(
    rig, tmp_path, capsys, how
):
    dark(rig, how)
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.source == "single" and profile.reference == "DSC0019.ARW"
    assert profile.curves == 10  # the partial fits' tone curves are used too
    with (look_of(tmp_path) / profile.file).open("rb") as handle:
        tags = read_tags(handle)
    assert PROFILE_TONE_CURVE in tags and not any(tag in tags for tag in HUE_SAT_TAGS)
    out = capsys.readouterr().out
    line = (
        f"{MODEL}：照片太暗，颜色拟合不完整，只用了 DSC0019.ARW 一张的颜色矩阵，没有色相饱和度表。"
    )
    assert out.count(line) == 1 and "--" not in line
    (dng,) = [r for r in rig.look_programs.renders if r["out"].suffix == ".dng"]
    assert dng["file"] == "DSC0019.ARW" and dng["env"]["LIGHTCRAFT_CAMERA_PROFILES"].endswith(
        "empty"
    )
    probes = [r for r in rig.look_programs.renders if r["out"].suffix != ".dng"]
    assert len(probes) == (20 if how == "calibrated" else 10)  # no probe run is added


def test_a_profile_without_the_hue_sat_map_is_used_and_not_made_again(rig, tmp_path, capsys):
    dark(rig, "no_calibration")
    assert go(rig, tmp_path) == 0
    first = read_look(tmp_path / "proj")
    renders = len(rig.look_programs.renders)
    assert go(rig, tmp_path) == 0
    assert read_look(tmp_path / "proj") == first and len(rig.look_programs.renders) == renders
    assert not read_look(tmp_path / "proj").profiles[0].file.endswith(".part")
    # a key frame whose profile LightCraft changed would be named in a line of the text output
    out = capsys.readouterr()
    assert "不是 Lapse 的固定配置" not in out.out + out.err


def test_photos_too_dark_with_no_fit_line_at_all_fail_as_before(rig, tmp_path, capsys):
    dark(rig, "no_calibration")
    rig.look_programs.without_jpeg = ALL_FILES
    assert go(rig, tmp_path) == 1
    assert "没有一张拟合完整" in capsys.readouterr().err
    assert not (tmp_path / "proj" / "look").exists()


@pytest.mark.parametrize("knob", ["dng_fails", "part_of_the_map"])
def test_a_failed_dark_generation_leaves_no_look(rig, tmp_path, capsys, knob):
    dark(rig, "no_calibration")
    if knob == "dng_fails":
        rig.look_programs.dng_fails = True
    else:
        rig.look_programs.map_only_if_complete = False
        tags = dng_tags()
        del tags[HUE_SAT_TAGS[1]]  # some of the three, not all: an error naming the tag
        rig.look_programs.dng_tags = tags
        rig.look_programs.partial = ALL_FILES
    assert go(rig, tmp_path) == 1
    err = capsys.readouterr().err
    assert ("渲染不出 DNG" in err) if knob == "dng_fails" else ("ProfileHueSatMapData1" in err)
    assert not (tmp_path / "proj" / "look").exists()
    assert not (tmp_path / "proj" / "cache" / "look").exists()


def test_a_cancel_in_the_dark_branch_leaves_no_look(rig, tmp_path):
    """The cancel comes at the DNG render of the fallback reference: the first DNG render, which
    is reached only after the dark branch chose its reference and wrote its notice line."""
    dark(rig, "no_calibration")
    guard.init([rig.footage])
    dng_renders = []

    def runner(args, **kwargs):
        if any(str(a).endswith(".dng") for a in args):
            dng_renders.append(args)
            raise guard.RunCancelled("cancelled")
        return rig(args, **kwargs)

    with pytest.raises(guard.RunCancelled):
        generate_look(
            tmp_path / "proj",
            rig.footage,
            {MODEL: [(i, f"DSC{i:04d}.ARW") for i in range(FIRST, LAST + 1)]},
            FIRST,
            LAST,
            version="0.23.0",
            runner=runner,
        )
    assert len(dng_renders) == 1 and "DSC0019.ARW" in str(dng_renders[0][2])
    assert not (tmp_path / "proj" / "look").exists()
    assert not (tmp_path / "proj" / "cache" / "look").exists()


def test_too_few_photos_use_the_one_photo_and_say_so(rig, tmp_path, capsys):
    rig.look_programs.calibrated_models = set()  # `calibrate` writes nothing
    partial = {f"DSC{i:04d}.ARW" for i in (4, 7)}
    rig.look_programs.partial = partial
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.source == "single" and profile.curves == 10 - 2  # no incomplete fit's curve
    assert (
        f"{MODEL}：可用的照片不够合成配色，只用了 {profile.reference} 一张的配色。"
        in capsys.readouterr().out
    )
    (dng,) = [r for r in rig.look_programs.renders if r["out"].suffix == ".dng"]
    assert dng["env"]["LIGHTCRAFT_CAMERA_PROFILES"].endswith("empty")


def test_incomplete_fits_still_give_their_tone_when_calibrated(rig, tmp_path):
    rig.look_programs.partial = {f"DSC{i:04d}.ARW" for i in (4, 7)}
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    assert profile.source == "calibrated" and profile.curves == 10


def test_two_models_get_two_profiles_made_from_their_own_frames(rig, tmp_path):
    rig.look_programs.model_of = lambda file: "A" if int(file[3:7]) % 2 == 0 else "B"
    rig.look_programs.builtin = False
    assert go(rig, tmp_path) == 0
    record = read_look(tmp_path / "proj")
    assert sorted(p.model for p in record.profiles) == ["A", "B"]
    assert len({p.file for p in record.profiles}) == 2
    for profile in record.profiles:
        parity = 0 if profile.model == "A" else 1
        assert all(int(n[3:7]) % 2 == parity for n in profile.samples)
    assert len(rig.look_programs.calibrations) == 2
    # in the render libraries each frame is merged with the profile id of its own model
    ids = {}
    for state in rig.render_libraries.libraries.values():
        for entry in state["profiles"].values():
            # LightCraft renamed the file on import: lapse-<name> in its Profiles folder
            ids[entry["file"].split("\\")[-1].removeprefix("lapse-")] = entry["id"]
        for photo, settings in state["settings"].items():
            file = state["photos"][photo]
            model = rig.look_programs.model_of(file)
            wanted = next(p.file for p in record.profiles if p.model == model)
            assert settings["profile"]["id"] == ids[wanted]


@pytest.mark.parametrize(
    ("knob", "text"),
    [
        ("without_jpeg", "没有一张拟合完整"),
        ("dng_fails", "渲染不出 DNG"),
        ("missing_tag", "ForwardMatrix1"),
    ],
)
def test_a_generation_that_cannot_finish_fails_naming_model_item_and_file_and_leaves_no_look(
    rig,
    tmp_path,
    capsys,
    knob,
    text,
):
    if knob == "without_jpeg":
        rig.look_programs.without_jpeg = {f"DSC{i:04d}.ARW" for i in range(0, 40)}
    elif knob == "dng_fails":
        rig.look_programs.dng_fails = True
    else:
        tags = dng_tags()
        del tags[50964]
        rig.look_programs.dng_tags = tags
    assert go(rig, tmp_path) == 1
    err = capsys.readouterr().err
    assert MODEL in err and text in err
    assert "--no-fixed-look" in err and "画面可能闪动或跳色" in err
    assert not (tmp_path / "proj" / "look").exists()
    assert not (tmp_path / "proj" / "cache" / "look").exists()
    assert rig.calls_of("render") == [] and rig.render_libraries.exports == []


def test_a_fit_line_of_an_unknown_shape_fails_the_generation_naming_model_file_and_the_switch(
    rig, tmp_path, capsys
):
    rig.look_programs.fit_text = lambda file: (
        "[profile] Arw camera look: CameraTone a shape not known\n"
    )
    assert go(rig, tmp_path) == 1
    err = capsys.readouterr().err
    assert MODEL in err and "DSC00" in err and "--no-fixed-look" in err
    assert not (tmp_path / "proj" / "look").exists()


def test_a_photo_with_no_readable_model_fails_naming_the_file(rig, tmp_path, capsys):
    rig.look_programs.model_of = lambda file: None if file == "DSC0010.ARW" else "ILCE"
    assert go(rig, tmp_path) == 1
    assert "DSC0010.ARW" in capsys.readouterr().err
    assert not (tmp_path / "proj" / "look").exists()


def test_a_cancel_in_the_middle_leaves_no_half_made_look(rig, tmp_path):
    from lapse import render as _render  # noqa: F401

    seen = []

    def runner(args, **kwargs):
        seen.append(args)
        if len(seen) == 14:  # in the middle of the second probe round
            raise guard.RunCancelled("cancelled")
        return rig(args, **kwargs)

    models = {MODEL: [(i, f"DSC{i:04d}.ARW") for i in range(FIRST, LAST + 1)]}
    (tmp_path / "proj").mkdir()
    guard.init([rig.footage])
    with pytest.raises(guard.RunCancelled):
        generate_look(
            tmp_path / "proj", rig.footage, models, FIRST, LAST, version="0.23.0", runner=runner
        )
    assert not (tmp_path / "proj" / "look").exists()
    assert not (tmp_path / "proj" / "cache" / "look").exists()


def test_generation_reports_each_probe_render_and_each_step_and_ends_at_the_total(rig, tmp_path):
    reported = []
    models = {MODEL: [(i, f"DSC{i:04d}.ARW") for i in range(FIRST, LAST + 1)]}
    (tmp_path / "proj").mkdir()
    guard.init([rig.footage])
    generate_look(
        tmp_path / "proj",
        rig.footage,
        models,
        FIRST,
        LAST,
        version="0.23.0",
        runner=rig,
        progress=lambda done, total: reported.append((done, total)),
    )
    renders = len(rig.look_programs.renders)  # probes of both rounds and the DNG
    dones = [d for d, _ in reported]
    assert dones == sorted(dones) and len(set(dones)) == len(dones)  # one report per render/step
    assert reported[0][0] == 0 and reported[-1][0] == reported[-1][1]
    assert len(reported) >= renders


def probe_run(rig, tmp_path, runner, **kwargs):
    models = {MODEL: [(i, f"DSC{i:04d}.ARW") for i in range(FIRST, LAST + 1)]}
    (tmp_path / "proj").mkdir(exist_ok=True)
    guard.init([rig.footage])
    return generate_look(
        tmp_path / "proj",
        rig.footage,
        models,
        FIRST,
        LAST,
        version="0.23.0",
        runner=runner,
        **kwargs,
    )


def test_probe_renders_run_four_at_a_time_at_the_probe_size(rig, tmp_path):
    import threading
    import time

    from lapse.fixed_look import PROBE_SIZE
    from lapse.render import MAX_PARALLEL

    assert (PROBE_SIZE, MAX_PARALLEL) == (320, 4)
    lock, running, peak, sizes = threading.Lock(), [0], [0], []

    def runner(args, **kwargs):
        if "--size" not in args:
            return rig(args, **kwargs)  # calibrate and the DNG
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
            sizes.append(args[args.index("--size") + 1])
        time.sleep(0.05)
        try:
            return rig(args, **kwargs)
        finally:
            with lock:
                running[0] -= 1

    probe_run(rig, tmp_path, runner)
    assert 2 <= peak[0] <= MAX_PARALLEL
    assert set(sizes) == {str(PROBE_SIZE)}


def test_a_cancel_during_the_probes_stops_the_running_ones_and_leaves_nothing(rig, tmp_path):
    import threading

    started, release = threading.Event(), threading.Event()
    calls = []

    def runner(args, cancelled=lambda: False, **kwargs):
        calls.append(args)
        started.set()
        while not cancelled() and not release.is_set():
            release.wait(0.01)
        if cancelled():
            raise guard.RunCancelled("cancelled")
        return rig(args, **kwargs)

    stop = threading.Event()
    threading.Thread(target=lambda: (started.wait(5), stop.set()), daemon=True).start()
    with pytest.raises(guard.RunCancelled):
        probe_run(rig, tmp_path, runner, cancelled=stop.is_set)
    assert len(calls) <= 4  # the ones queued behind the running four never started
    assert not (tmp_path / "proj" / "look").exists()
    assert not (tmp_path / "proj" / "cache" / "look").exists()


def test_the_first_failed_probe_stops_the_others_and_is_named(rig, tmp_path):
    def runner(args, **kwargs):
        if "--size" in args and args[2].name == "DSC0019.ARW":
            import subprocess

            return subprocess.CompletedProcess(args, 3, b"", b"")
        return rig(args, **kwargs)

    with pytest.raises(LookError, match="DSC0019"):
        probe_run(rig, tmp_path, runner)
    assert not (tmp_path / "proj" / "cache" / "look").exists()


# --- LC-AC34: when the profile is made again --------------------------------------------------


def generation_calls(rig):
    return len(rig.look_programs.renders) + len(rig.look_programs.calibrations)


def test_an_existing_profile_is_used_as_it_is_and_the_range_may_change(rig, tmp_path):
    assert go(rig, tmp_path) == 0
    made = generation_calls(rig)
    before = {p.name: p.read_bytes() for p in look_of(tmp_path).iterdir()}
    assert go(rig, tmp_path) == 0 and generation_calls(rig) == made
    assert go(rig, tmp_path, "--range", "6,30") == 0 and generation_calls(rig) == made
    assert {p.name: p.read_bytes() for p in look_of(tmp_path).iterdir()} == before


def damaged(kind, tmp_path, rig):
    (profile,) = read_look(tmp_path / "proj").profiles
    path = look_of(tmp_path) / profile.file
    if kind == "deleted":
        path.unlink()
    elif kind == "changed":
        path.write_bytes(path.read_bytes() + b"x")
    elif kind == "version":
        data = json.loads((look_of(tmp_path) / "look.json").read_text("utf-8"))
        data["version"] = "0.22.0"
        (look_of(tmp_path) / "look.json").write_text(json.dumps(data), "utf-8")
    elif kind == "json":
        (look_of(tmp_path) / "look.json").unlink()
    elif kind == "model":
        data = json.loads((look_of(tmp_path) / "look.json").read_text("utf-8"))
        data["profiles"][0]["model"] = "OTHER"
        (look_of(tmp_path) / "look.json").write_text(json.dumps(data), "utf-8")


@pytest.mark.parametrize("kind", ["deleted", "changed", "version", "json", "model", "rebuild"])
def test_each_unusable_profile_is_made_again_and_the_same_content_changes_nothing(
    rig, tmp_path, kind
):
    assert go(rig, tmp_path) == 0
    made, renders = generation_calls(rig), len(rig.calls_of("render"))
    first = {p.name: p.read_bytes() for p in look_of(tmp_path).iterdir()}
    extra = ["--rebuild-look"] if kind == "rebuild" else []
    if kind != "rebuild":
        damaged(kind, tmp_path, rig)
    assert go(rig, tmp_path, *extra) == 0
    assert generation_calls(rig) > made
    assert {p.name: p.read_bytes() for p in look_of(tmp_path).iterdir()} == first
    # the profile is byte for byte the same: step 4 is not stale, nothing is rendered again
    assert len(rig.calls_of("render")) == renders
    assert rig.result.look["changed"] is False


def test_a_profile_with_other_content_makes_step_4_stale_and_everything_renders_again(
    rig, tmp_path
):
    assert go(rig, tmp_path) == 0
    renders = len(rig.calls_of("render"))
    before = {p.name for p in look_of(tmp_path).iterdir()}
    rig.look_programs.dng_tags = dng_tags(second=True)
    assert go(rig, tmp_path, "--rebuild-look") == 0
    assert rig.result.look["changed"] is True
    assert len(rig.calls_of("render")) == renders + 2 * FRAMES  # previews and the film frames
    after = {p.name for p in look_of(tmp_path).iterdir()}
    assert len(after - before) == 1 and len(before - after) == 1  # the old file is gone


def test_a_model_the_profile_lacks_makes_it_again(rig, tmp_path):
    assert go(rig, tmp_path, "--range", "4,20") == 0
    made = generation_calls(rig)
    rig.look_programs.model_of = lambda file: "ILCE" if int(file[3:7]) < 22 else "NEW"
    assert go(rig, tmp_path, "--range", "4,30") == 0
    assert generation_calls(rig) > made
    assert sorted(p.model for p in read_look(tmp_path / "proj").profiles) == ["ILCE", "NEW"]


def test_a_project_made_before_the_profile_is_made_again_and_says_so(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--no-fixed-look") == 0
    assert not (tmp_path / "proj" / "look").exists() and rig.result.look is None
    path = tmp_path / "proj" / "project.json"
    data = json.loads(path.read_text("utf-8"))
    data.pop("look_basis")  # as an older project: no record
    path.write_text(json.dumps(data), "utf-8")
    assert look_staleness(tmp_path / "proj", True).reason == "no_record"
    renders = len(rig.calls_of("render"))
    capsys.readouterr()
    assert go(rig, tmp_path) == 0
    assert "这个项目以前是按逐张拟合出的片。" in capsys.readouterr().out
    assert rig.result.look["changed"] is True
    assert len(rig.calls_of("render")) == renders + 2 * FRAMES
    assert load_project(tmp_path).look_basis is not None


def test_the_switch_off_changes_nothing_in_the_run_but_makes_a_finished_project_stale(
    rig, tmp_path
):
    assert go(rig, tmp_path) == 0
    made = generation_calls(rig)
    renders = len(rig.calls_of("render"))
    assert look_staleness(tmp_path / "proj", False).reason == "switch"
    assert go(rig, tmp_path, "--no-fixed-look") == 0
    assert generation_calls(rig) == made and rig.result.look is None
    assert len(rig.calls_of("render")) == renders + 2 * FRAMES
    settings = json.loads((tmp_path / "proj" / "settings" / "DSC0010.json").read_text("utf-8"))
    assert settings["profile"] == BASE["profile"]  # the read-back value, nothing applied
    assert go(rig, tmp_path) == 0 and rig.result.look["changed"] is True  # and on again


def test_the_staleness_function_only_reads_project_files(rig, tmp_path):
    assert go(rig, tmp_path) == 0
    project = tmp_path / "proj"
    guard.reset()
    calls = len(rig.calls)
    assert look_staleness(project, True).stale is False
    assert look_staleness(project, False).stale is True
    (look_of(tmp_path) / "look.json").unlink()  # not usable: the content is not known yet
    assert look_staleness(project, True).stale is False
    assert look_check(project, "0.23.0", [MODEL]).reason == "missing"
    assert len(rig.calls) == calls and look_staleness(tmp_path / "none", True).stale is False


# --- LC-R17 item 7, LC-R20 item 1 and 3, use in the renders ---------------------------------


def test_every_frame_has_the_profile_a_custom_white_balance_and_its_hash_in_the_stamp(
    rig, tmp_path
):
    keyed = copy.deepcopy(BASE)
    keyed["wb"].update(mode="asShot", temp=5396.0, tint=4.0)
    rig.default_grading = keyed
    assert go(rig, tmp_path) == 0
    (profile,) = read_look(tmp_path / "proj").profiles
    ids = {
        e["file"].split("\\")[-1].removeprefix("lapse-"): e["id"]
        for s in rig.render_libraries.libraries.values()
        for e in s["profiles"].values()
    }
    for state in rig.render_libraries.libraries.values():
        for settings in state["settings"].values():
            assert settings["profile"] == {"id": ids[profile.file], "amount": 100.0}
            assert (settings["wb"]["mode"], settings["wb"]["scale"]) == ("custom", "kelvin")
    for stamp in (tmp_path / "proj" / "render").glob("*.stamp"):
        assert f" profile={profile.sha256} settings=" in stamp.read_text("utf-8")
    assert rig.render_libraries.environments  # the export pass ran with the fit printed


def test_a_relative_white_balance_cannot_use_the_profile(rig, tmp_path, capsys):
    rig.default_grading = relative(BASE)
    assert go(rig, tmp_path) == 1
    err = capsys.readouterr().err
    assert "scale: kelvin" in err and "--no-fixed-look" in err
    assert go(rig, tmp_path, "--no-fixed-look") == 0  # the old behaviour still works


def test_a_profile_missing_in_the_library_after_the_import_fails_the_step(rig, tmp_path, capsys):
    rig.render_libraries.drop_profiles = True
    assert go(rig, tmp_path) == 1
    assert "里没有配置文件" in capsys.readouterr().err
    assert rig.render_libraries.exports == []


def test_a_camera_look_line_in_the_export_means_the_profile_was_not_applied(rig, tmp_path, capsys):
    rig.render_libraries.stderr = fit_line(1)
    assert go(rig, tmp_path) == 1
    assert "固定相机配置没有套上" in capsys.readouterr().err
    assert not list((tmp_path / "proj" / "preview").glob("*.jpg"))
    assert not list((tmp_path / "proj" / "preview").glob("*.stamp"))


def test_with_the_switch_off_the_export_stderr_is_not_looked_at(rig, tmp_path):
    rig.render_libraries.stderr = fit_line(1)
    assert go(rig, tmp_path, "--no-fixed-look") == 0


# --- LC-AC35: the key frames ------------------------------------------------------------------


def edit(rig, tmp_path, monkeypatch, **kwargs):
    import subprocess

    from lapse.lightcraft import edit_in_lightcraft

    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", "/opt/lightcraft/lightcraft")

    def runner(args, **kw):
        if str(args[0]) == "/opt/lightcraft/lightcraft":
            return subprocess.CompletedProcess(args, 0, b"", b"")
        return rig(args, **kw)

    library = tmp_path / "proj" / "lightcraft-library"
    files = [rig.footage / "DSC0004.ARW"]
    return edit_in_lightcraft(library, files, tmp_path / "proj", runner=runner, **kwargs), runner


def test_the_profile_goes_on_new_key_frames_only_and_touches_nothing_else(
    rig, tmp_path, monkeypatch
):
    assert go(rig, tmp_path) == 0
    record = read_look(tmp_path / "proj")
    from lapse.fixed_look import RenderLook, dcp_paths

    models = {f"DSC{i:04d}.ARW": MODEL for i in range(FIRST, LAST + 1)}
    render_look = RenderLook(
        models, dcp_paths(tmp_path / "proj", record), {p.model: p.sha256 for p in record.profiles}
    )
    library = tmp_path / "proj" / "lightcraft-library"
    rig.catalog = {"DSC0004.ARW": 7, "DSC0033.ARW": 8}
    applier = keyframe_applier(rig, library, tmp_path / "proj", render_look)
    before = len(rig.calls)
    applier(ImportResult("ok", "", (7,), (8,), (), 0))
    new = [a for a, _ in rig.calls[before:] if a[1] == "run"]
    commands = [(a[4], json.loads(a[5])) for a in new if len(a) > 5]
    selects = [p for c, p in commands if c == "library.select"]
    merges = [p for c, p in commands if c == "develop.merge"]
    assert selects == [{"ids": [7]}]  # the duplicate (8) is left alone
    (merge,) = merges
    assert set(merge["settings"]) == {"profile"} and merge["settings"]["profile"]["amount"] == 100.0
    imported = [e["id"] for e in rig.profiles[str(library)].values()]
    assert merge["settings"]["profile"]["id"] in imported


def test_a_key_frame_that_lost_the_profile_is_listed_and_the_next_edit_puts_it_back(
    rig, tmp_path, monkeypatch, capsys
):
    assert go(rig, tmp_path) == 0
    library = tmp_path / "proj" / "lightcraft-library"
    capsys.readouterr()
    rig.catalog = {"DSC0004.ARW": 11, "DSC0033.ARW": 12}
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 0
    assert rig.result.look_overridden == ["DSC0004.ARW", "DSC0033.ARW"]  # both read back lc.color
    out = capsys.readouterr().out
    assert "关键帧 DSC0004.ARW、DSC0033.ARW 在 LightCraft 里的配置不是 Lapse 的固定配置" in out
    assert rig.result.look["profiles"][0]["model"] == MODEL
    (entry,) = rig.profiles[str(library)].values()
    for number in (11, 12):  # the user's grading now carries the Lapse profile
        graded = copy.deepcopy(BASE)
        graded["profile"] = {"id": entry["id"], "amount": 100.0}
        rig.gradings[number] = graded
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 0
    assert rig.result.look_overridden == []
    # the next edit applies it again to the one that lost it
    rig.gradings[11] = copy.deepcopy(BASE)
    assert go(rig, tmp_path, "--from", "3", "--to", "3") == 0 and rig.result.look_overridden == [
        "DSC0004.ARW"
    ]
    import lapse.fixed_look as fixed_look

    record = read_look(tmp_path / "proj")
    from lapse.fixed_look import RenderLook, dcp_paths

    models = {f"DSC{i:04d}.ARW": MODEL for i in range(FIRST, LAST + 1)}
    render_look = RenderLook(
        models, dcp_paths(tmp_path / "proj", record), {p.model: p.sha256 for p in record.profiles}
    )
    before = len(rig.calls)
    fixed_look.keyframe_applier(rig, library, tmp_path / "proj", render_look, ["DSC0004.ARW"])(
        ImportResult("ok", "", (), (11, 12), (), 0)
    )
    merges = [
        json.loads(a[5]) for a, _ in rig.calls[before:] if len(a) > 5 and a[4] == "develop.merge"
    ]
    assert merges == [{"settings": {"profile": {"id": entry["id"], "amount": 100.0}}}]


# --- the results, the phases, the help ---------------------------------------------------------


def test_the_json_summary_has_look_and_look_overridden(rig, tmp_path, capsys):
    assert go(rig, tmp_path, "--json") == 0
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["look"]["changed"] is False
    (profile,) = summary["look"]["profiles"]
    assert (profile["model"], profile["source"]) == (MODEL, "calibrated")
    assert profile["file"].startswith("lapse-") and summary["look_overridden"] == []
    assert go(rig, tmp_path, "--json", "--no-fixed-look") == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["look"] is None


def test_the_look_phase_comes_after_the_read_back_of_the_key_frames(rig, tmp_path):
    from lapse import headless
    from lapse.headless import RunOptions

    events = []
    guard.init([rig.footage])
    options = RunOptions(
        rig.footage.resolve(),
        tmp_path / "proj",
        tmp_path / "x.mp4",
        clip_range=SUGGESTED,
        to_step=4,
    )
    headless.run_headless(
        options,
        reader=rig.reader,
        decoder=rig.decoder,
        runner=rig,
        out=lambda text: None,
        phase=lambda *event: events.append(event),
    )
    kinds = [e[0] for e in events]
    assert kinds.index("readback") < kinds.index("look")
    assert kinds.index("look") < kinds.index("whitebalance") < kinds.index("transition")
    look = [e for e in events if e[0] == "look"]
    assert look[0][1] == 0 and look[-1][1] == look[-1][2]  # from nothing done to all done
    assert [e[1] for e in look] == sorted(e[1] for e in look)


def test_the_help_of_the_switch_says_the_picture_may_flicker_or_jump_in_colour(capsys):
    import lapse.__main__ as entry

    with pytest.raises(SystemExit):
        entry.main(["run", "--help"])
    text = capsys.readouterr().out
    assert "--no-fixed-look" in text and "画面可能闪动或跳色" in text and "--rebuild-look" in text


def test_the_mcp_run_parameter_fixed_look_defaults_to_true(tmp_path):
    import inspect

    from lapse import mcp_server

    source = inspect.getsource(mcp_server)
    assert "fixed_look: bool = True" in source and "fixed_look=fixed_look" in source


# --- LC-R20 item 3 is a plain test for `camera look:` ------------------------------------------

REFUSED_ONLY = (
    "camera look: fitted matrix [[1,2,3],[4,5,6],[7,8,9]] tinted grey by 3.3x and no grey anchor "
    "fixes it: refused\n[profile] camera look partial (tone, chroma)\n"
)


def preview_exports(rig):
    return len(rig.render_names("preview"))


@pytest.mark.parametrize(
    "stderr",
    [
        REFUSED_ONLY,
        "[profile] Arw camera look: a shape a newer LightCraft prints\n",
        fit_line(1),
        "[profile] camera look holdout RMS 0.33069 -> 0.03887 (3765 channels)\n",  # no colon
    ],
    ids=["refused-only", "unknown-shape", "full-line", "no-colon"],
)
def test_any_camera_look_text_voids_the_batch_and_the_next_run_exports_every_frame(
    rig, tmp_path, capsys, stderr
):
    rig.render_libraries.stderr = stderr
    assert go(rig, tmp_path) == 1
    assert "固定相机配置没有套上" in capsys.readouterr().err
    preview = tmp_path / "proj" / "preview"
    assert not list(preview.glob("*.jpg")) and not list(preview.glob("*.stamp"))
    done = preview_exports(rig)
    rig.render_libraries.stderr = ""
    assert go(rig, tmp_path) == 0
    assert preview_exports(rig) - done == FRAMES  # no frame of the voided batch was skipped


def test_an_error_while_the_batch_is_checked_leaves_no_stamp_and_nothing_is_skipped(
    rig, tmp_path, monkeypatch
):
    from lapse.render_library import RenderBatch

    real = RenderBatch.check_export_stderr
    seen = []

    def check(self, library, jobs, stderr):
        seen.append(library)
        if len(seen) == 2:  # the second library's check fails in the middle
            raise RuntimeError("the check broke")
        return real(self, library, jobs, stderr)

    monkeypatch.setattr(RenderBatch, "check_export_stderr", check)
    assert go(rig, tmp_path) == 1
    preview = tmp_path / "proj" / "preview"
    assert not list(preview.glob("*.stamp")) and not list(preview.glob("*.jpg"))
    done = preview_exports(rig)
    monkeypatch.setattr(RenderBatch, "check_export_stderr", real)
    assert go(rig, tmp_path) == 0
    assert preview_exports(rig) - done == FRAMES


def test_a_failed_export_with_a_camera_look_line_keeps_no_stamp(rig, tmp_path):
    rig.render_libraries.stderr = fit_line(1)
    rig.fail_render_in = "preview"  # one library's export fails and its stderr has the line too
    assert go(rig, tmp_path) == 1
    assert not list((tmp_path / "proj" / "preview").glob("*.stamp"))
