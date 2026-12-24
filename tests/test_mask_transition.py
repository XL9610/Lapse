"""TR-R10 masks move between key frames: TR-AC14 (pure functions on the recorded masks) and
TR-AC15 (the option, `mask_notes` and the text lines through the stand-in CLI)."""

import copy
import json
from pathlib import Path

import pytest

from lapse import guard, headless
from lapse.core.mask_transition import mask_interpolator, mask_notes
from lapse.core.project import Project, from_dict, to_dict
from lapse.core.transition import interpolate
from lapse.core.transition_frames import transition_frames, with_mask_transition
from lapse.core.workflow import STALE_TABLE, Change, Status, Workflow
from lapse.i18n import t
from lapse.project import create, open_project
from tests.test_render import env  # noqa: F401
from tests.test_run import BASE, FOLDER_FRAMES, go, load_project
from tests.test_run import rig as _rig

rig = _rig  # the stand-ins of test_run
LC = Path(__file__).parent / "fixtures" / "lightcraft"


def _masks(name):
    return json.loads((LC / f"develop_get_mask_{name}.json").read_text("utf-8"))["result"]["masks"]


LINEAR_A, LINEAR_B = _masks("linear_DSC00163"), _masks("linear_DSC00180")
RADIAL_A = _masks("radial_DSC00163")
NAMES = [f"DSC{i:04d}.ARW" for i in range(101)]


def _params(masks):
    return {"masks": copy.deepcopy(masks), "light": {"exposure": 0.0}}


def _keys(*mask_lists, positions=(0, 100)):
    return [(p, _params(m)) for p, m in zip(positions, mask_lists, strict=True)]


def _radial(**shape):
    masks = copy.deepcopy(RADIAL_A)
    masks[0]["components"][0]["shape"].update(shape)
    return masks


def _angle(at, position):
    return at(position)[0]["components"][0]["shape"]["angle"]


# TR-AC14


def test_linear_mask_halfway_and_on_the_keyframes():
    at = mask_interpolator(_keys(LINEAR_A, LINEAR_B))
    mid = at(50)[0]
    assert mid["adjust"]["exposure"] == pytest.approx(-0.375, abs=1e-9)
    assert mid["adjust"]["amount"] == pytest.approx(75, abs=1e-9)
    shape = mid["components"][0]["shape"]
    assert shape["start"]["y"] == pytest.approx(0.28, abs=1e-9)
    assert shape["end"]["y"] == pytest.approx(0.57, abs=1e-9)
    assert shape["start"]["x"] == 0.5 and shape["end"]["x"] == 0.5
    for key in ("name", "visible", "id", "invert", "on_photo"):
        assert mid[key] == LINEAR_A[0][key]
    assert at(25)[0]["adjust"]["exposure"] == pytest.approx(-0.4125, abs=1e-9)
    assert at(0) == LINEAR_A and at(100) == LINEAR_B
    assert at(-5) == LINEAR_A and at(500) == LINEAR_B


def test_radial_mask_halfway():
    b = _radial(center={"x": 0.70, "y": 0.30}, rx=0.24, angle=35.0, feather=30.0)
    shape = mask_interpolator(_keys(RADIAL_A, b))(50)[0]["components"][0]["shape"]
    assert (shape["center"]["x"], shape["center"]["y"]) == pytest.approx((0.66, 0.325))
    assert shape["rx"] == pytest.approx(0.21)
    assert shape["angle"] == pytest.approx(25.0)
    assert shape["feather"] == pytest.approx(40.0)
    assert shape["ry"] == 0.12 and shape["kind"] == "radial"


@pytest.mark.parametrize(
    ("a", "b", "mid", "quarter"),
    [(170, -170, 180, 175), (10, 50, 30, 20), (0, 90, 45, 22.5), (350, 10, 360, 355)],
)
def test_the_angle_takes_the_shorter_way_modulo_180(a, b, mid, quarter):
    at = mask_interpolator(_keys(_radial(angle=float(a)), _radial(angle=float(b))))
    assert _angle(at, 50) == pytest.approx(mid)
    assert _angle(at, 25) == pytest.approx(quarter)
    assert _angle(at, 0) == a and _angle(at, 100) == b  # the stored numbers on the keyframes


def test_the_angle_is_unwrapped_along_the_run_before_the_smooth_fit():
    angles = (170.0, -170.0, -150.0)
    keys = _keys(*(_radial(angle=a) for a in angles), positions=(0, 100, 200))
    at = mask_interpolator(keys, "smooth")
    first = [_angle(at, p) for p in range(1, 100)]
    second = [_angle(at, p) for p in range(101, 200)]
    assert all(170 <= v <= 190 for v in first) and all(190 <= v <= 210 for v in second)
    assert [_angle(at, p) for p in (0, 100, 200)] == [170.0, -170.0, -150.0]


# a different mask: the earlier one is kept


def _other(edit):
    masks = copy.deepcopy(LINEAR_B)
    edit(masks)
    return masks


def _set_kind(masks):
    masks[0]["components"][0]["shape"]["kind"] = "brush"


def _radial_instead(masks):
    masks[0]["components"] = copy.deepcopy(RADIAL_A[0]["components"])


def _add_component(masks):
    masks[0]["components"].append(copy.deepcopy(masks[0]["components"][0]))


def _invert_mask(masks):
    masks[0]["invert"] = True


def _invert_component(masks):
    masks[0]["components"][0]["invert"] = True


def _other_op(masks):
    masks[0]["components"][0]["op"] = "subtract"


def _other_id(masks):
    masks[0]["id"] = 2


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (_other_id, "missing"),
        (lambda m: m.clear(), "missing"),
        (_radial_instead, "different"),
        (_add_component, "different"),
        (_invert_mask, "different"),
        (_invert_component, "different"),
        (_other_op, "different"),
        (_set_kind, "unsupported"),
    ],
)
def test_masks_that_do_not_match_keep_the_earlier_one(edit, reason):
    keys = _keys(LINEAR_A, _other(edit))
    assert all(mask_interpolator(keys)(p) == LINEAR_A for p in (1, 50, 99))
    assert mask_notes(keys, NAMES)[0] == {
        "from": "DSC0000.ARW",
        "to": "DSC0100.ARW",
        "mask_id": 1,
        "name": "Sky",
        "reason": reason,
    }


def test_matching_ones_move_and_the_others_do_not_and_the_order_is_the_earlier_ones():
    a = copy.deepcopy(LINEAR_A) + copy.deepcopy(RADIAL_A)
    a[1]["id"] = 2
    b = [copy.deepcopy(LINEAR_B[0])]  # the radial mask is not in B
    out = mask_interpolator(_keys(a, b))(50)
    assert [m["id"] for m in out] == [1, 2]
    assert out[0]["adjust"]["exposure"] == pytest.approx(-0.375)
    assert out[1] == a[1]
    b_first = [copy.deepcopy(a[1]), copy.deepcopy(LINEAR_B[0])]
    assert [m["id"] for m in mask_interpolator(_keys(a, b_first))(50)] == [1, 2]
    assert mask_notes(_keys(a, b), NAMES)[0]["reason"] == "missing"


def test_a_mask_only_in_the_later_keyframe_appears_on_it_and_is_noted():
    keys = _keys([], LINEAR_B)
    assert mask_interpolator(keys)(50) == []
    assert mask_interpolator(keys)(100) == LINEAR_B
    assert [n["reason"] for n in mask_notes(keys, NAMES)] == ["missing"]


def test_everything_matching_gives_no_notes():
    assert mask_notes(_keys(LINEAR_A, LINEAR_B), NAMES) == []


def _exposure_masks(value):
    masks = copy.deepcopy(LINEAR_A)
    masks[0]["adjust"]["exposure"] = value
    return masks


def _exposures(at, positions):
    return [at(p)[0]["adjust"]["exposure"] for p in positions]


def test_smooth_over_three_keyframes_does_not_overshoot():
    masks = (_exposure_masks(0.0), _exposure_masks(-1.0), _exposure_masks(-1.0))
    at = mask_interpolator(_keys(*masks, positions=(0, 100, 200)), "smooth")
    assert _exposures(at, range(100, 201, 10)) == pytest.approx([-1.0] * 11)
    first = _exposures(at, range(0, 101, 10))
    assert first == sorted(first, reverse=True)
    assert first[5] != pytest.approx(-0.5)  # not the straight line
    assert _exposures(at, (0, 100, 200)) == [0.0, -1.0, -1.0]


def test_smooth_uses_the_run_of_matching_keyframes_only():
    breaks = copy.deepcopy(LINEAR_A)
    breaks[0]["invert"] = True
    keys = _keys(_exposure_masks(0.0), _exposure_masks(-1.0), breaks, positions=(0, 100, 200))
    at = mask_interpolator(keys, "smooth")
    straight = mask_interpolator(keys[:2], "linear")
    assert [at(p)[0] for p in range(0, 100, 7)] == [straight(p)[0] for p in range(0, 100, 7)]
    assert at(150) == keys[1][1]["masks"]


def test_smooth_is_the_same_routine_as_the_other_numbers():
    values = (0.0, -1.0, -0.2)
    keys = _keys(*(_exposure_masks(v) for v in values), positions=(0, 100, 200))
    plain = [(p, {"adjust": {"exposure": v}}) for p, v in zip((0, 100, 200), values, strict=True)]
    at = mask_interpolator(keys, "smooth")
    for p in (10, 60, 130, 170):
        assert _exposures(at, [p])[0] == interpolate(plain, p, "smooth")["adjust"]["exposure"]


def test_interpolated_masks_share_nothing_with_the_keyframes():
    keys = _keys(LINEAR_A, LINEAR_B)
    out = mask_interpolator(keys)(50)
    out[0]["components"][0]["shape"]["start"]["x"] = 9
    out[0]["adjust"]["exposure"] = 9
    assert keys[0][1]["masks"] == LINEAR_A


def _full(masks, exposure):
    params = copy.deepcopy(BASE)
    params["masks"] = copy.deepcopy(masks)
    params["light"]["exposure"] = exposure
    return params


def _frames(**options):
    keyframes = {NAMES[0]: _full(LINEAR_A, 0.0), NAMES[100]: _full(LINEAR_B, 1.0)}
    lum = [100 + 3 * (i % 7) for i in range(101)]
    frames = transition_frames(keyframes, NAMES, lum, [0.0] * 101, 0, 100, BASE, **options)
    return keyframes, frames


def test_level_does_not_touch_the_exposure_of_a_mask():
    keyframes, frames = _frames(level_enabled=True, level_strength=100.0)
    moved, _ = with_mask_transition(frames, keyframes, NAMES, 0, 100)
    assert any(f.corr != 0 for f in moved)
    for f in moved:
        want = -0.45 + (-0.3 + 0.45) * f.position / 100
        assert f.params["masks"][0]["adjust"]["exposure"] == pytest.approx(want)
        assert f.params["light"]["exposure"] == pytest.approx(f.position / 100 + f.corr)


def test_only_the_masks_of_the_frames_change():
    keyframes, frames = _frames()
    moved, notes = with_mask_transition(frames, keyframes, NAMES, 0, 100)
    assert notes == []
    assert [{k: v for k, v in f.params.items() if k != "masks"} for f in moved] == [
        {k: v for k, v in f.params.items() if k != "masks"} for f in frames
    ]
    assert frames[50].params["masks"] == LINEAR_A  # the input is not changed


def test_without_the_step_every_frame_has_the_earlier_keyframes_masks():
    _, frames = _frames()
    for f in frames:
        assert f.params["masks"] == (LINEAR_B if f.position == 100 else LINEAR_A)


# TR-AC15: the setting


@pytest.fixture
def footage(tmp_path):
    folder = tmp_path / "footage"
    folder.mkdir()
    guard.init([folder])
    yield folder
    guard.reset()


def test_setting_round_trips_and_an_old_project_is_off(footage, tmp_path):
    project = Project(footage=footage, mask_transition=True)
    assert from_dict(json.loads(json.dumps(to_dict(project)))).mask_transition is True
    project_dir = tmp_path / "proj"
    create(project_dir, footage)
    assert open_project(project_dir).project.mask_transition is False
    file = project_dir / "project.json"
    data = json.loads(file.read_text("utf-8"))
    del data["mask_transition"]
    del data["workflow"]["inputs"]["MASK_TRANSITION"]
    file.write_text(json.dumps(data), "utf-8")
    before = file.read_bytes()
    assert open_project(project_dir).project.mask_transition is False
    assert file.read_bytes() == before


def test_a_change_makes_steps_4_5_6_stale_and_back():
    assert STALE_TABLE[Change.MASK_TRANSITION] == frozenset({4, 5, 6})
    wf = Workflow()
    wf.set_input(Change.MASK_TRANSITION, False)
    for step in (4, 5, 6):
        wf.complete(step)
    wf.set_input(Change.MASK_TRANSITION, True)
    assert wf.stale_steps() == {4, 5, 6}
    assert wf.stale_causes(5) == [Change.MASK_TRANSITION]
    wf.set_input(Change.MASK_TRANSITION, False)
    assert wf.stale_steps() == set()


def test_an_old_projects_finished_steps_are_not_stale_until_it_changes(footage, tmp_path):
    wf = Workflow()
    for step in (4, 5, 6):
        wf.complete(step)
    project_dir = tmp_path / "old"
    create(project_dir, footage)
    project = open_project(project_dir).project
    project.workflow = wf
    data = to_dict(project)
    del data["mask_transition"]
    del data["workflow"]["inputs"]["MASK_TRANSITION"]
    for record in data["workflow"]["steps"].values():
        record["basis"].pop("MASK_TRANSITION", None)
    old = from_dict(json.loads(json.dumps(data))).workflow
    assert old.status(4) is Status.DONE and old.stale_steps() == set()
    old.adopt_unrecorded(Change.MASK_TRANSITION, False)
    old.set_input(Change.MASK_TRANSITION, True)
    assert old.stale_steps() == {4, 5, 6}


# TR-AC15: the stand-in CLI

K1, K2, K3 = 4, 15, 33


def _mask_keyframes(rig, tmp_path, third):
    """Key frames 4, 15 and 33 of a project made by a first run: two sky masks that match, then
    ``third`` as the masks of the last one."""
    assert go(rig, tmp_path, "--level", "0") == 0
    project = load_project(tmp_path)
    project.keyframes = {}
    for index, masks in ((K1, LINEAR_A), (K2, LINEAR_B), (K3, third)):
        project.keyframes[f"DSC{index:04d}.ARW"] = _full(masks, 0.0)
    headless.save(tmp_path / "proj", project)


def _settings(tmp_path, index):
    path = tmp_path / "proj" / "settings" / f"DSC{index:04d}.json"
    return json.loads(path.read_text("utf-8"))


def _summary(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_option_on_moves_the_masks_and_notes_the_pair_that_cannot(rig, tmp_path, capsys):
    _mask_keyframes(rig, tmp_path, [])
    capsys.readouterr()
    assert go(rig, tmp_path, "--level", "0", "--mask-transition", "on", "--to", "5") == 0
    assert load_project(tmp_path).mask_transition is True
    out = capsys.readouterr().out.splitlines()
    exposures = [
        _settings(tmp_path, i)["masks"][0]["adjust"]["exposure"] for i in range(K1, K2 + 1)
    ]
    assert exposures[0] == -0.45 and exposures[-1] == -0.3
    assert exposures == sorted(exposures) and len(set(exposures)) == len(exposures)
    assert _settings(tmp_path, K2 + 3)["masks"] == LINEAR_B  # the pair that does not match
    expected = t(
        "run.line_mask_not_moved",
        from_file="DSC0015.ARW",
        to_file="DSC0033.ARW",
        name="Sky",
        reason=t("run.mask_reason.missing"),
    )
    assert out.count(expected) == 1 and sum("Sky" in x for x in out) == 1
    done = t("run.line_done", step=4, name=headless.step_name(4), details="").rstrip()
    assert out[out.index(expected) - 1].startswith(done)
    assert go(rig, tmp_path, "--level", "0", "--to", "4", "--json") == 0
    assert _summary(capsys)["mask_notes"] == [
        {
            "from": "DSC0015.ARW",
            "to": "DSC0033.ARW",
            "mask_id": 1,
            "name": "Sky",
            "reason": "missing",
        }
    ]


def test_everything_matching_gives_an_empty_list_and_no_line(rig, tmp_path, capsys):
    _mask_keyframes(rig, tmp_path, LINEAR_B)
    capsys.readouterr()
    assert go(rig, tmp_path, "--level", "0", "--mask-transition", "on", "--to", "4") == 0
    assert "Sky" not in capsys.readouterr().out
    assert go(rig, tmp_path, "--level", "0", "--to", "4", "--json") == 0
    assert _summary(capsys)["mask_notes"] == []  # the stored setting is kept
    assert go(rig, tmp_path, "--level", "0", "--mask-transition", "off", "--to", "4", "--json") == 0
    assert _summary(capsys)["mask_notes"] is None


def test_option_off_writes_what_the_frames_were_without_the_feature(rig, tmp_path, capsys):
    """Two key frames with different masks: every file is today's frame, parameter for parameter."""
    _mask_keyframes(rig, tmp_path, LINEAR_B)
    assert go(rig, tmp_path, "--level", "0", "--to", "5") == 0
    project = load_project(tmp_path)
    first, last = project.clip_range
    names = [f"DSC{i:04d}.ARW" for i in range(FOLDER_FRAMES)]
    frames = transition_frames(
        project.keyframes,
        names,
        [100.0] * FOLDER_FRAMES,
        [0.0] * FOLDER_FRAMES,
        first,
        last,
        BASE,
        level_enabled=False,
    )
    assert project.mask_transition is False
    for f in frames:
        written = (tmp_path / "proj" / "settings" / f"{Path(f.file).stem}.json").read_text("utf-8")
        assert json.loads(written) == f.params
        assert f.params["masks"] == (LINEAR_A if f.position < K2 else LINEAR_B)
    capsys.readouterr()
    assert go(rig, tmp_path, "--level", "0", "--to", "4", "--json") == 0
    assert _summary(capsys)["mask_notes"] is None


def test_a_change_of_the_setting_makes_the_steps_stale(rig, tmp_path):
    assert go(rig, tmp_path, "--level", "0") == 0
    assert load_project(tmp_path).workflow.stale_steps() == set()
    assert go(rig, tmp_path, "--level", "0", "--mask-transition", "on", "--to", "4") == 0
    wf = load_project(tmp_path).workflow
    assert 5 in wf.stale_steps() and wf.stale_causes(5) == [Change.MASK_TRANSITION]


def test_other_values_exit_with_code_2(rig, tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        go(rig, tmp_path, "--mask-transition", "maybe")
    assert stop.value.code == 2
    assert "--mask-transition" in capsys.readouterr().err


def test_option_is_refused_outside_step_4(rig, tmp_path, capsys):
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "5", "--mask-transition", "on", "--json") == 2
    event = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert event["code"] == "bad_args" and "--mask-transition" in event["message"]


def test_more_than_five_masks_list_five_and_the_total():
    notes = [
        {"from": "a", "to": "b", "mask_id": i, "name": f"M{i}", "reason": "different"}
        for i in range(7)
    ]
    lines = headless.mask_notes_lines(notes)
    assert len(lines) == 6 and "M4" in lines[4] and "M5" not in "".join(lines[:5])
    assert lines[5] == t("run.line_mask_not_moved_total", total=7, listed=5)
    assert len(headless.mask_notes_lines(notes[:5])) == 5


def test_mcp_run_takes_mask_transition_and_status_reports_the_notes(tmp_path):
    from mcp import Client

    from tests.test_mcp import Bench, call, complete_run, drive, listing, refusal

    bench = Bench(tmp_path)
    before = listing(bench.footage)

    async def scenario():
        async with Client(bench.params()) as client:
            text = await refusal(client, "run", **bench.args(mask_transition="maybe"))
            assert "bad_args" in text and "mask_transition" in text
            status = await complete_run(client, bench, to_step=4, mask_transition="on")
            assert status["mask_notes"] == []
            status = await complete_run(client, bench, to_step=4, mask_transition="off")
            assert status["mask_notes"] is None
            await call(client, "status", project=str(bench.project))

    drive(scenario())
    assert load_project(tmp_path, "proj").mask_transition is False
    assert listing(bench.footage) == before


# masks of a shape never recorded, numbers that are not finite, names with control characters


def _lacking(masks, edit):
    out = copy.deepcopy(masks)
    edit(out[0])
    return out


def _no_shape(mask):
    del mask["components"][0]["shape"]


def _no_kind(mask):
    del mask["components"][0]["shape"]["kind"]


def _no_op(mask):
    del mask["components"][0]["op"]


def _no_components(mask):
    del mask["components"]


def _no_adjust(mask):
    del mask["adjust"]


def _no_invert(mask):
    del mask["invert"]


def _no_id(mask):
    del mask["id"]


@pytest.mark.parametrize(
    "edit",
    [_no_shape, _no_kind, _no_op, _no_components, _no_adjust, _no_invert, _no_id],
)
@pytest.mark.parametrize("side", ["earlier", "later"])
def test_a_mask_lacking_what_matching_reads_is_unsupported_and_carried(edit, side):
    a, b = LINEAR_A, LINEAR_B
    a, b = (_lacking(a, edit), b) if side == "earlier" else (a, _lacking(b, edit))
    for curve in ("linear", "smooth"):
        keys = _keys(a, b)
        assert mask_interpolator(keys, curve)(50) == a
        assert mask_interpolator(keys, curve)(100) == b
    note = mask_notes(_keys(a, b), NAMES)[0]
    assert note["reason"] == (
        "unsupported" if edit is not _no_id or side == "earlier" else "missing"
    )
    _, notes = with_mask_transition(
        _frames_of(_keys(a, b)), dict(_named(_keys(a, b))), NAMES, 0, 100
    )
    assert notes[0]["reason"] == note["reason"]


def _named(keys):
    return [(NAMES[p], params) for p, params in keys]


def _frames_of(keys):
    from lapse.core.transition_frames import FrameResult

    return [
        FrameResult(p, NAMES[p], 0.0, 0.0, copy.deepcopy(keys[0][1]), False) for p in range(101)
    ]


def test_things_that_are_not_masks_are_carried_unchanged():
    a = [*copy.deepcopy(LINEAR_A), "text", None, {"id": [1]}]
    keys = _keys(a, LINEAR_B)
    assert mask_interpolator(keys)(50)[1:] == a[1:]
    assert [n["reason"] for n in mask_notes(keys, NAMES)] == ["unsupported"] * 3


def test_unknown_keys_of_a_matching_mask_are_carried_from_the_earlier_keyframe():
    a, b = copy.deepcopy(LINEAR_A), copy.deepcopy(LINEAR_B)
    a[0]["extra"] = {"k": [1, 2]}
    a[0]["components"][0]["shape"]["feather"] = 5.0
    a[0]["components"][0]["other"] = "x"
    b[0]["extra"] = {"k": [9]}
    mid = mask_interpolator(_keys(a, b))(50)[0]
    assert mid["extra"] == {"k": [1, 2]} and mid["components"][0]["other"] == "x"
    assert mid["components"][0]["shape"]["feather"] == 5.0
    assert mid["adjust"]["exposure"] == pytest.approx(-0.375)


def test_a_brush_without_any_expected_key_does_not_stop_the_other_masks():
    brush = {"id": 7, "name": "Brush", "strokes": [[0, 0, 1]]}
    keys = _keys([*copy.deepcopy(LINEAR_A), brush], [*copy.deepcopy(LINEAR_B), brush])
    out = mask_interpolator(keys, "smooth")(50)
    assert out[0]["adjust"]["exposure"] == pytest.approx(-0.375) and out[1] == brush
    assert mask_notes(keys, NAMES)[0]["reason"] == "unsupported"


@pytest.mark.parametrize(
    ("edit", "item"),
    [
        (lambda m: m[0]["adjust"].update(exposure=float("nan")), "adjust.exposure"),
        (
            lambda m: m[0]["components"][0]["shape"]["end"].update(y=float("inf")),
            "components.0.shape.end.y",
        ),
    ],
)
def test_a_number_that_is_not_finite_stops_the_transition(edit, item):
    from lapse.core.mask_transition import NonFiniteMaskNumber

    bad = copy.deepcopy(LINEAR_B)
    edit(bad)
    keyframes = {NAMES[0]: _full(LINEAR_A, 0.0), NAMES[100]: _full(bad, 1.0)}
    _, frames = _frames()
    with pytest.raises(NonFiniteMaskNumber) as stop:
        with_mask_transition(frames, keyframes, NAMES, 0, 100)
    assert (stop.value.file, stop.value.name, stop.value.item) == (NAMES[100], "Sky", item)


def test_the_step_fails_naming_the_file_the_mask_and_the_item(rig, tmp_path, capsys):
    _mask_keyframes(rig, tmp_path, LINEAR_B)
    project = load_project(tmp_path)
    project.keyframes["DSC0033.ARW"]["masks"][0]["adjust"]["exposure"] = float("nan")
    headless.save(tmp_path / "proj", project)
    capsys.readouterr()
    assert go(rig, tmp_path, "--level", "0", "--mask-transition", "on", "--to", "4") != 0
    text = capsys.readouterr()
    want = t("run.mask_not_finite", file="DSC0033.ARW", name="Sky", item="adjust.exposure")
    assert want in text.out + text.err


def test_mask_transition_in_project_json_must_be_a_boolean():
    from lapse.core.project_check import check_data, safe_data

    for value in (1, "on", None, [True]):
        items = check_data({"mask_transition": value})
        assert [i.key for i in items] == ["mask_transition"]
        data, new = safe_data({"mask_transition": value}, items)
        assert data["mask_transition"] is False and new["mask_transition"] is False
    assert check_data({"mask_transition": True}) == []
    assert check_data({"mask_transition": False}) == []
    assert check_data({}) == []


def test_control_characters_in_a_name_are_replaced_in_the_line_but_not_in_the_note():
    note = {"from": "a", "to": "b", "mask_id": 1, "name": "S\x1b[31mk\ny\x7f", "reason": "missing"}
    (line,) = headless.mask_notes_lines([note])
    assert "S [31mk y " in line and not any(c in line for c in "\x1b\n\x7f")
    assert note["name"] == "S\x1b[31mk\ny\x7f"


def test_notes_are_null_until_step_4_has_run(rig, tmp_path, capsys):
    _mask_keyframes(rig, tmp_path, LINEAR_B)
    assert go(rig, tmp_path, "--level", "0", "--mask-transition", "on", "--to", "4") == 0
    capsys.readouterr()
    assert go(rig, tmp_path, "--to", "3", "--json") == 0
    assert _summary(capsys)["mask_notes"] is None
    assert go(rig, tmp_path, "--from", "4", "--to", "4", "--json") == 0
    assert _summary(capsys)["mask_notes"] == []
    assert go(rig, tmp_path, "--from", "5", "--to", "5", "--json") == 0
    assert _summary(capsys)["mask_notes"] is None


# the window


def test_every_change_has_a_reason_in_the_window():
    from lapse.ui_state import STALE_REASONS

    assert set(STALE_REASONS) == set(Change)
    assert STALE_REASONS[Change.MASK_TRANSITION]


def test_a_step_stale_for_the_mask_setting_has_a_status_and_a_reason():
    from lapse.ui_state import STALE_REASONS, _stale_reasons
    from tests.test_ui_state import CONFIGURED, project

    p = project()
    p.workflow.set_input(Change.MASK_TRANSITION, False)
    for step in (4, 5, 6):
        p.workflow.complete(step)
    p.workflow.set_input(Change.MASK_TRANSITION, True)
    from lapse.ui_state import build_state

    for step in build_state(p, CONFIGURED)["steps"][3:6]:
        assert (step["state"], step["detail"]) == ("过期", STALE_REASONS[Change.MASK_TRANSITION])
    assert _stale_reasons(p.workflow, 5) == [STALE_REASONS[Change.MASK_TRANSITION]]


# the stamps of the rendered images (LC-R19) and key frames that were never graded (KF-R6)


def _stamps(frames, tmp_path):
    from lapse.render import stamp_text_of

    for frame in frames:
        if not (tmp_path / frame.file).exists():
            (tmp_path / frame.file).write_bytes(b"photo")
    project = Project(footage=tmp_path)
    return {f.position: stamp_text_of(project, f, 960, 90, "0.23.0") for f in frames}


def test_only_the_frames_whose_masks_moved_get_another_stamp(tmp_path):
    keyframes, frames = _frames()
    moved, _ = with_mask_transition(frames, keyframes, NAMES, 0, 100)
    before, after = _stamps(frames, tmp_path), _stamps(moved, tmp_path)
    changed = {p for p in before if before[p] != after[p]}
    assert changed == set(range(1, 100))  # the key frames and nothing else keep their image
    again, _ = with_mask_transition(frames, keyframes, NAMES, 0, 100)
    assert _stamps(again, tmp_path) == after  # the same masks, the same stamp


def test_a_stamp_does_not_change_when_the_option_stays_off(tmp_path):
    _, frames = _frames()
    _, again = _frames()
    assert _stamps(frames, tmp_path) == _stamps(again, tmp_path)


def test_a_keyframe_that_was_never_graded_is_not_an_endpoint():
    graded = {NAMES[0]: _full(LINEAR_A, 0.0), NAMES[100]: _full(LINEAR_B, 1.0)}
    with_empty = {**graded, NAMES[50]: {}}
    _, frames = _frames()
    plain, notes = with_mask_transition(frames, graded, NAMES, 0, 100)
    got, notes_with = with_mask_transition(frames, with_empty, NAMES, 0, 100)
    assert [f.params for f in got] == [f.params for f in plain]
    assert notes_with == notes == []
    # the pair is the two graded ones, so a mask the empty key frame would not have is no gap
    assert got[50].params["masks"][0]["adjust"]["exposure"] == pytest.approx(-0.375)


def test_an_ungraded_keyframe_makes_no_note_and_breaks_no_run(tmp_path):
    from lapse.core.keyframes import transition_keys

    keyframes = {
        NAMES[0]: _full(LINEAR_A, 0.0),
        NAMES[40]: {},
        NAMES[100]: _full(LINEAR_B, 1.0),
    }
    keys = transition_keys(keyframes, NAMES, 0, 100)
    assert [p for p, _ in keys] == [0, 100]
    assert mask_notes(keys, NAMES) == []


# TR-R10 item 7 and the last sentence of TR-AC15: the masks written are read back and compared


def _moved_frames(env_):
    from lapse.render import build_frames
    from tests.lc_libraries import LibraryRunner
    from tests.test_render import make_project

    footage, proj = env_
    keys = {}
    project, names, lum, exposure = make_project(footage, n=8)
    for index, masks in ((0, RADIAL_A), (7, _radial(center={"x": 0.70, "y": 0.30}))):
        params = copy.deepcopy(project.keyframes[names[index]])
        params["masks"] = copy.deepcopy(masks)
        keys[names[index]] = params
    project.keyframes = keys
    project.mask_transition = True
    frames = build_frames(proj, project, names, lum, exposure, runner=LibraryRunner())
    frames, _ = with_mask_transition(frames, project.keyframes, names, 0, 7)
    return proj, project, frames


def test_moved_masks_are_written_and_a_read_back_without_them_stops_the_batch(env):  # noqa: F811
    from lapse.render import render_frames
    from lapse.render_library import ReadBackMismatch
    from tests.lc_libraries import LibraryRunner

    proj, project, frames = _moved_frames(env)
    centres = [f.params["masks"][0]["components"][0]["shape"]["center"]["x"] for f in frames]
    assert centres[0] == 0.62 and centres[-1] == 0.70 and centres == sorted(centres)
    ok = LibraryRunner()
    render_frames(proj, project, frames, size=960, quality=90, runner=ok)
    assert len(ok.libraries.exports) == len(frames)
    target = frames[3]

    def ignored(file, settings):
        if file == target.file:  # LightCraft ignores the mask and gives back the centre
            settings["masks"][0]["components"][0]["shape"]["center"] = {"x": 0.5, "y": 0.5}
        return settings

    for folder in ("render", "settings"):
        for old in (proj / folder).glob("*"):
            old.unlink()
    runner = LibraryRunner()
    runner.libraries.tamper = ignored
    with pytest.raises(ReadBackMismatch) as error:
        render_frames(proj, project, frames, size=960, quality=90, runner=runner)
    text = str(error.value)
    assert str(target.position) in text and target.file in text and "masks" in text
    assert runner.libraries.exports == []
    assert not list((proj / "render").glob("*"))


# TR-AC17 recipe: the owner's comparison, off on the left and on on the right


@pytest.mark.parametrize("stored", ["off", "on"])
def test_tr_ac17_leaves_the_project_matching_its_files(rig, tmp_path, monkeypatch, stored):
    from tests.test_run import _review_module

    _mask_keyframes(rig, tmp_path, LINEAR_B)
    assert go(rig, tmp_path, "--level", "0", "--mask-transition", stored, "--deflicker", "on") == 0
    review = _review_module()
    monkeypatch.setattr(review.tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", str(rig.footage))
    real = headless.run_headless
    runs = []

    def staged(options, **kwargs):
        runs.append(options.mask_transition)
        return real(options, reader=rig.reader, decoder=rig.decoder, runner=rig, **kwargs)

    monkeypatch.setattr(headless, "run_headless", staged)
    assert "TR-AC17" in review.RECIPES
    review.tr_ac17(project=tmp_path / "proj")
    assert runs == [stored == "off", stored == "on"]
    project = load_project(tmp_path)
    assert project.mask_transition is (stored == "on")
    assert project.workflow.inputs[Change.MASK_TRANSITION] is (stored == "on")
    assert not project.workflow.stale_causes(4) and not project.workflow.stale_causes(5)
    exposures = [_settings(tmp_path, i)["masks"][0]["adjust"]["exposure"] for i in (8, 12)]
    assert (exposures[0] != exposures[1]) is (stored == "on")
