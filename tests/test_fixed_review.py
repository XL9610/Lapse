"""The recipes LC-AC37, LC-AC38 and LC-AC39 of tools/review.py (they need LightCraft and the
footage on Windows): registration, `--plan` that writes and starts nothing, a missing variable
named, and the jitter measure."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def review():
    spec = importlib.util.spec_from_file_location("review_fixed", ROOT / "tools" / "review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("key", ["LC-AC37", "LC-AC38", "LC-AC39"])
def test_the_recipe_is_registered_and_its_plan_starts_and_writes_nothing(
    review, key, capsys, monkeypatch
):
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    assert key in review.RECIPES
    assert review.main([key, "--plan"]) == 0
    out = capsys.readouterr().out
    assert f"{key} plan" in out and "LAPSE_FOOTAGE_FUJI_SUNSET" in out


@pytest.mark.parametrize("key", ["LC-AC37", "LC-AC38", "LC-AC39"])
def test_without_the_variables_the_recipe_names_what_is_missing(review, key, monkeypatch):
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    with pytest.raises(SystemExit, match="LAPSE_LIGHTCRAFT_CLI"):
        review.RECIPES[key]()


def frame(level, colour=(1.0, 1.0, 1.0), size=(24, 32)):
    """A synthetic linear frame: a ramp from dark to bright scaled by ``level`` and tinted."""
    import numpy as np

    ramp = np.linspace(0.05, 1.0, size[0] * size[1]).reshape(size)[..., None]
    return ramp * level * np.array(colour)[None, None, :]


def steady(first, last, level=0.5):
    n = 3  # the neighbours each side
    return {p: frame(level) for p in range(first - n, last + n + 1)}


def test_a_steady_sequence_has_no_deviation_and_a_flicker_is_measured(review):
    series = review.lc_ac39_series(steady(10, 20))
    assert set(series) == set(range(10, 21))  # every position with both neighbours
    assert max(ev for ev, _ in series.values()) == pytest.approx(0.0, abs=1e-9)
    frames = steady(10, 20)
    frames[15] = frame(0.5 * 2**0.05)  # 0.05 EV brighter than its neighbours
    series = review.lc_ac39_series(frames)
    assert series[15][0] == pytest.approx(0.05, abs=1e-6)
    assert series[14][0] == pytest.approx(0.05 / 2, abs=1e-6)  # one of its two neighbours
    frames = steady(10, 20)
    frames[15] = frame(0.5, colour=(1.0, 1.0, 1.1))  # a colour step
    assert review.lc_ac39_series(frames)[15][1] > 0.001


def test_a_problem_frame_that_cannot_be_measured_is_an_error_naming_it(review):
    on = review.lc_ac39_series(steady(290, 300))  # Dawn's 233, 234 are not in it
    off = review.lc_ac39_series(steady(290, 300))
    with pytest.raises(SystemExit, match=r"frame 233 of dawn"):
        review.lc_ac39_verdicts("dawn", on, off, {})


def test_the_verdicts_follow_the_item(review):
    problems = review.LC_AC39_PROBLEMS["dawn"]
    frames = steady(225, 297)
    on = review.lc_ac39_series(frames)
    off = review.lc_ac39_series(frames)
    assert review.lc_ac39_verdicts("dawn", on, off, {})["ok"] is True
    jumpy = dict(frames)
    jumpy[233] = frame(0.5 * 2**0.05)  # 0.05 EV off: too much...
    on = review.lc_ac39_series(jumpy)
    assert review.lc_ac39_verdicts("dawn", on, off, {})["ok"] is False
    raw = {p: (0.05, 0.0) for p in problems}  # ...unless the RAW does the same (within 0.005)
    assert review.lc_ac39_verdicts("dawn", on, off, raw)["frames"][233]["ok"] is True
    # new flicker: the profile-on stretch jitters more than the off one by over 0.002 EV
    off_ok = review.lc_ac39_series(frames)
    noisy = dict(frames)
    noisy[260] = frame(0.5 * 2**0.02)
    result = review.lc_ac39_verdicts("dawn", review.lc_ac39_series(noisy), off_ok, {})
    assert result["no_new_flicker"] is False and result["ok"] is False


def test_moonset_261_is_judged_by_its_colour(review):
    frames = steady(255, 485)
    off = review.lc_ac39_series(frames)
    assert review.lc_ac39_verdicts("moonset", review.lc_ac39_series(frames), off, {})["ok"]
    tinted = dict(frames)
    tinted[261] = frame(0.5, colour=(1.0, 1.0, 1.05))
    result = review.lc_ac39_verdicts("moonset", review.lc_ac39_series(tinted), off, {})
    assert result["frames"][261]["ok"] is False


def test_a_hard_jump_is_found_and_a_missing_frame_is_an_error(review):
    frames = {p: frame(0.5) for p in range(348, 379)}
    assert review.lc_ac39_hard_jump(frames, 348, 377) == pytest.approx(0.0, abs=1e-9)
    frames[360] = frame(0.5, colour=(1.2, 1.0, 0.8))
    assert review.lc_ac39_hard_jump(frames, 348, 377) > 3.0
    del frames[370]
    with pytest.raises(SystemExit, match="frame 370"):
        review.lc_ac39_hard_jump(frames, 348, 377)


def test_the_photo_of_a_frame_is_the_file_of_its_row_not_a_sidecar(review, tmp_path):
    folder = tmp_path / "dawn"
    folder.mkdir()
    (folder / "DSC02764.ARW").write_bytes(b"raw")
    (folder / "DSC02764.xmp").write_text("<x/>")  # the Dawn folder has one next to every frame
    rows = {268: "DSC02764.ARW"}
    assert review._lc_photo(folder, rows, 268, "LC-AC37") == folder / "DSC02764.ARW"
    with pytest.raises(SystemExit, match="frame 269"):
        review._lc_photo(folder, rows, 269, "LC-AC37")
    rows[270] = "DSC02766.ARW"  # a row whose photo is not there
    with pytest.raises(SystemExit, match="does not exist"):
        review._lc_photo(folder, rows, 270, "LC-AC37")


def test_the_sequence_comes_from_frames_csv_and_the_largest_difference_is_per_pixel(
    review, tmp_path
):
    from PIL import Image

    (tmp_path / "frames.csv").write_text(
        "position,file,lum\n268,DSC02764.ARW,0\n269,DSC02765.ARW,0\n", encoding="utf-8"
    )
    assert review._lc_sequence(tmp_path) == {268: "DSC02764.ARW", 269: "DSC02765.ARW"}
    one, two = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGB", (4, 4), (10, 10, 10)).save(one)
    other = Image.new("RGB", (4, 4), (10, 10, 10))
    other.putpixel((1, 1), (13, 10, 10))
    other.save(two)
    assert review._lc_largest_difference(one, two) == 3
    Image.new("RGB", (5, 4)).save(tmp_path / "c.png")
    with pytest.raises(SystemExit, match="differ in size"):
        review._lc_largest_difference(one, tmp_path / "c.png")


def test_the_plan_says_what_is_measured_and_what_is_not(review, capsys, monkeypatch):
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    assert review.main(["LC-AC39", "--plan"]) == 0
    out = capsys.readouterr().out
    assert "ten luminance bands" in out and "not measured" in out and "233" in out
    assert review.main(["LC-AC37", "--plan"]) == 0
    assert "512" in capsys.readouterr().out
    assert review.main(["LC-AC38", "--plan"]) == 0
    out = capsys.readouterr().out
    assert "'moonset': 'single'" in out and "'sunset': 'calibrated'" in out
    assert "colours used at generation" in out and "one report line per condition" in out
    assert "none of the hue/sat tags" in out


def test_a_frame_missing_inside_the_run_is_an_error_naming_it_not_a_gap(review):
    frames = steady(10, 30)
    del frames[20]
    with pytest.raises(SystemExit, match="frame 20"):
        review.lc_ac39_series(frames.__getitem__, range(10, 31), "the run")
    with pytest.raises(SystemExit, match="frame 20 of the run"):
        review.lc_ac39_series(lambda p: frames[p], [18], "the run")  # 20 is a neighbour of 18


def test_one_frame_each_side_are_compared_and_three_each_side_are_needed(review):
    frames = steady(10, 30)
    frames[19] = frame(0.5 * 2**0.06)
    series = review.lc_ac39_series(frames, [18, 20, 21])
    assert series[20][0] == pytest.approx(0.06 / 2, abs=1e-6)  # 19 is one of its two neighbours
    assert series[18][0] == pytest.approx(0.06 / 2, abs=1e-6)
    assert series[21][0] == pytest.approx(0.0, abs=1e-9)  # 19 is two away: not compared
    del frames[23]  # p+3 of 20: the median window needs it
    with pytest.raises(SystemExit, match="frame 23 of the run"):
        review.lc_ac39_series(frames, [20])


def test_a_problem_frame_does_not_enter_the_jitter_of_the_rest_of_the_clip(review):
    frames = steady(600, 610)
    off = review.lc_ac39_series(frames)
    frames[605] = frame(0.5 * 2**0.5)  # 0.5 EV on Sunset's problem frame
    on = review.lc_ac39_series(frames)
    assert on[605][0] == pytest.approx(0.5, abs=1e-6)
    result = review.lc_ac39_verdicts("sunset", on, off, {})
    assert result["frames"][605]["ok"] is False
    # its two neighbours see half of it and stay in; the frame itself is left out, on and off
    assert result["jitter_on"][0] == pytest.approx(0.25, abs=1e-6)
    assert result["jitter_off"][0] == pytest.approx(0.0, abs=1e-9)


def test_pixels_at_or_below_the_floor_are_in_no_band(review, monkeypatch):
    import numpy as np

    def scene(position):
        rng = np.random.default_rng(position)
        picture = frame(0.5, size=(40, 40)).copy()
        dark = 5e-5 * np.exp(1.5 * rng.standard_normal((40, 20, 3)))  # wild relative noise
        picture[:, :20] = dark
        return picture

    frames = {p: scene(p) for p in range(0, 15)}
    assert max(ev for ev, _ in review.lc_ac39_series(frames).values()) < 0.005
    monkeypatch.setattr(review, "LC_AC39_FLOOR", 0.0)  # without the floor they make bands
    assert max(ev for ev, _ in review.lc_ac39_series(frames).values()) > 0.05


def test_the_runs_are_those_of_ft_ac1(review):
    assert review.LC_AC39_RUNS == {
        "sunset": (None, "4k"),
        "dawn": ((0, 297), "1080p"),
        "moonset": ((244, 521), "1080p"),
    }


def test_the_rendered_frames_are_read_by_their_row_and_a_missing_one_is_named(review, tmp_path):
    from PIL import Image

    (tmp_path / "render").mkdir()
    Image.new("RGB", (8, 8), (100, 100, 100)).save(tmp_path / "render" / "A1.jpg")
    load = review._lc_rendered(tmp_path, {5: "A1.ARW", 6: "A2.ARW"})
    assert load(5).shape == (8, 8, 3)
    with pytest.raises(SystemExit, match="frame 3 of a run"):  # 6 needs 3..9 and has none of them
        review.lc_ac39_series(load, [6], "a run")


def test_the_script_puts_the_repository_root_first_on_the_path(review):
    assert review.sys.path[0] == str(ROOT)


class Reached(Exception):
    """Raised by the stand-in for the long run: the recipe got that far."""


@pytest.mark.parametrize("key", ["LC-AC37", "LC-AC38", "LC-AC39"])
def test_the_guard_is_initialised_before_the_recipe_runs_anything_through_it(
    review, key, tmp_path, monkeypatch
):
    """The recipes call guarded functions (the lens database check of LC-AC39 was the first one,
    before any `guard.init`). A plan never reaches them, so it cannot show the gap; this runs the
    recipe with the real guard, a CLI that does not exist and the long run replaced by a stand-in
    up to the first thing that would run LightCraft: `GuardNotInitialisedError` must not appear."""
    from lapse import guard, lightcraft

    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    fake = SimpleNamespace(cli=tmp_path / "missing-cli", status="")
    monkeypatch.setattr(lightcraft, "lightcraft_config", lambda *a, **k: fake)
    for name, (variable, _) in review.LC_FIXED_SETS.items():
        (tmp_path / name).mkdir()
        monkeypatch.setenv(variable, str(tmp_path / name))

    def long_run(*args, **kwargs):
        raise Reached

    monkeypatch.setattr(review, "_lc_fixed_run", long_run)
    guard.reset()
    try:
        with pytest.raises(Exception) as caught:
            review.RECIPES[key]()
    finally:
        guard.reset()
    assert not isinstance(caught.value, guard.GuardNotInitialisedError)


def test_the_recipes_run_in_a_project_folder_that_exists(review, tmp_path, monkeypatch):
    """The real run asks `lightcraft-cli --version` with the project folder as working directory;
    a program started in a folder that does not exist fails (WinError 267 on Windows), the version
    is recorded as unknown and a later separate step is refused for the change. The stand-in of
    the run starts a program in that folder through the guard, as the version check does."""
    import sys

    from lapse import guard, headless

    seen = []

    def run_headless(options, **kwargs):
        done = guard.run([sys.executable, "-c", "pass"], outputs=[], cwd=options.project)
        seen.append(done.returncode)
        return None

    monkeypatch.setattr(headless, "run_headless", run_headless)
    guard.init([tmp_path / "footage"])
    try:
        project = tmp_path / "work" / "project"
        (tmp_path / "work").mkdir()
        review._lc_fixed_run(tmp_path / "footage", project, None, 4, True)
    finally:
        guard.reset()
    assert seen == [0] and project.is_dir()


@pytest.fixture
def stand_in_run(monkeypatch):
    """`run_headless` replaced by a stand-in that records whether the project folder exists and
    the guard lets it write there; the guard is reset first, as at the start of a recipe."""
    from lapse import guard, headless

    seen = []

    def run_headless(options, **kwargs):
        seen.append(options.project.is_dir() and guard.check_write(options.project / "x"))
        return None

    monkeypatch.setattr(headless, "run_headless", run_headless)
    guard.reset()
    yield seen
    guard.reset()


def test_a_recipe_that_never_set_up_the_guard_still_reaches_the_run_tr_ac7(
    review, stand_in_run, tmp_path, monkeypatch
):
    """TR-AC7 relied on `run_headless` to initialise the guard."""
    (tmp_path / "footage").mkdir()
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", str(tmp_path / "footage"))
    monkeypatch.setattr(review.tempfile, "mkdtemp", lambda prefix: str(tmp_path / "work"))
    (tmp_path / "work").mkdir()
    with pytest.raises(Exception) as caught:  # the stand-in made no project to read afterwards
        review.RECIPES["TR-AC7"]()
    from lapse import guard

    assert not isinstance(caught.value, guard.GuardNotInitialisedError)
    assert len(stand_in_run) == 1 and stand_in_run[0]


def test_a_recipe_set_up_by_open_project_and_one_set_up_itself_reach_the_run(
    review, stand_in_run, tmp_path, monkeypatch
):
    """The patterns of the other recipes: the guard set by `open_project` earlier in the recipe
    (TR-AC13, SEQ-AC19), and by `guard.init` (the rest); the write afterwards is still allowed."""
    from lapse import guard
    from lapse import project as project_store

    footage = tmp_path / "footage"
    footage.mkdir()
    project = tmp_path / "project"
    project_store.create(project, footage)
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", str(footage))
    monkeypatch.setattr(review.tempfile, "mkdtemp", lambda prefix: str(tmp_path / "work"))
    (tmp_path / "work").mkdir()
    guard.reset()
    with pytest.raises(BaseException) as caught:  # what follows the run needs real previews
        review.RECIPES["TR-AC13"](project=project)
    assert not isinstance(caught.value, guard.GuardNotInitialisedError)
    assert len(stand_in_run) >= 1 and all(stand_in_run)
    stand_in_run.clear()
    guard.init([footage])
    from lapse.headless import RunOptions

    review._run_in_project(RunOptions(footage, tmp_path / "again", tmp_path / "o.mp4"))
    assert stand_in_run and all(stand_in_run)
    guard.write_text(tmp_path / "outside.txt", "after the run")  # writes outside the project work


def moving_noisy(position, size=(96, 192), noise=0.05):
    """A steady scene (dark left, bright right, a soft edge) whose edge moves one pixel a frame,
    with seeded per-pixel noise of its own in every frame: nothing here flickers."""
    import numpy as np

    x = np.arange(size[1])[None, :, None]
    picture = 0.1 + 0.5 / (1 + np.exp(-(x - 80 - position) / 6.0))
    picture = np.broadcast_to(picture, size + (3,))
    rng = np.random.default_rng(1000 + position)
    return picture * np.clip(1 + noise * rng.standard_normal(picture.shape), 0.05, None)


def test_a_moving_edge_and_pixel_noise_are_no_flicker_and_a_real_step_is_found(review):
    frames = {p: moving_noisy(p) for p in range(7, 28)}
    positions = list(range(10, 25))
    steady_ev = max(ev for ev, _ in review.lc_ac39_series(frames, positions).values())
    assert steady_ev < 0.01
    frames[17] = frames[17] * 2**0.05  # one frame 0.05 EV brighter, noise and all
    series = review.lc_ac39_series(frames, positions)
    assert series[17][0] == pytest.approx(0.05, abs=0.015)
    assert series[16][0] == pytest.approx(0.05 / 2, abs=0.015)  # its neighbours see half
    assert series[18][0] == pytest.approx(0.05 / 2, abs=0.015)
    assert max(ev for p, (ev, _) in series.items() if p not in (16, 17, 18)) < 0.01
