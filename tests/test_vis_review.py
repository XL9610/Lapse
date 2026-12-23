"""VIS-AC11: the VIS-AC7 review recipe, on a synthetic project and a stand-in renderer.

ffmpeg and ffprobe must be installed (CI installs them); these tests fail, not skip, without them.
"""

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lapse import guard
from lapse.export import LABEL_BAND, ExportError

ROOT = Path(__file__).resolve().parent.parent
BEFORE, AFTER, THIRD = (200, 40, 40), (40, 200, 40), (40, 40, 200)
SIZE = (90, 162)
CROP = (0, 108, 90, 54)  # full width, bottom third of SIZE


@pytest.fixture
def review(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("review", ROOT / "tools" / "review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setenv("LAPSE_FOOTAGE_SKYTREE_SUNRISE", str(tmp_path / "footage"))
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    guard.init([tmp_path / "footage"])
    yield module
    guard.reset()


def _name(position):
    return f"DSC{(position * 7) % 298:04d}"


def _write_project(project, positions=range(298)):
    (project / "render" / "lut").mkdir(parents=True, exist_ok=True)
    lines = ["position,file"]
    for position in positions:
        lines.append(f"{position},{_name(position)}.jpg")
    # Not alphabetical, not numeric: the stems are scrambled against the positions.
    (project / "frames.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for position in range(298):
        for folder, colour in ((project / "render", BEFORE), (project / "render" / "lut", AFTER)):
            Image.new("RGB", SIZE, colour).save(folder / f"{_name(position)}.jpg", quality=100)


@pytest.fixture
def renderer(monkeypatch):
    calls = []

    def fake(options, *args, **kwargs):
        calls.append(options)
        _write_project(options.project)
        return 0

    monkeypatch.setattr("lapse.headless.run_headless", fake)
    return calls


def _probe(path):
    out = subprocess.run(
        [
            shutil.which("ffprobe"),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-count_frames",
            "-show_entries",
            "stream=width,height,nb_read_frames,r_frame_rate",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        check=True,
    )
    return json.loads(out.stdout)["streams"][0]


def _decode(path, index):
    info = _probe(path)
    out = subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            f"select=eq(n\\,{index})",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    shape = (info["height"], info["width"], 3)
    return np.frombuffer(out.stdout, np.uint8).reshape(shape).astype(int)


def _near(pixel, colour, tolerance=25):
    return all(abs(int(a) - b) <= tolerance for a, b in zip(pixel, colour, strict=True))


def test_registered_needs_footage_and_project_flag(review, monkeypatch, tmp_path, capsys):
    assert "VIS-AC7" in review.RECIPES
    monkeypatch.setenv("LAPSE_FOOTAGE_SKYTREE_SUNRISE", "")
    with pytest.raises(SystemExit, match="needs LAPSE_FOOTAGE_SKYTREE_SUNRISE"):
        review.main(["VIS-AC7"])
    assert list((tmp_path / "tmp").iterdir()) == []
    assert review.main(["TR-AC7", "--project", str(tmp_path)]) == 2
    assert "TR-AC7 takes no --project." in capsys.readouterr().out
    with pytest.raises(SystemExit, match="needs LAPSE_FOOTAGE_SKYTREE_SUNRISE"):
        review.main(["VIS-AC7", "--crop", "0,0,10,10", "--project", str(tmp_path / "p")])


def test_temp_run_videos(review, renderer, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(review, "CANDIDATES", {})
    import lapse.export

    seen = []
    real = lapse.export.encode_comparison

    def spy(versions, **kwargs):
        seen.append((versions, kwargs))
        return real(versions, **kwargs)

    monkeypatch.setattr(lapse.export, "encode_comparison", spy)
    out = review.vis_ac7()
    assert len(renderer) == 1
    options = renderer[0]
    assert options.clip_range == (0, 297) and options.deflicker == "on"
    assert out.name == "comparison" and out.parent.parent == tmp_path / "tmp"
    assert options.project.parent == out.parent
    # Only positions 225-297, in frames.csv order; the second call is the slow one.
    assert [name for name, _ in seen[0][0]] == ["去闪前", "去闪后"]
    expected = [f"{_name(p)}.jpg" for p in range(225, 298)]
    assert [Path(p).name for p in seen[0][0][0][1]] == expected
    assert [Path(p).name for p in seen[0][0][1][1]] == expected
    assert seen[0][1]["crop"] == CROP and seen[0][1]["slow_factor"] is None
    assert seen[1][1]["slow_factor"] == 5 and seen[1][1]["fps"] == 25
    full = _probe(out / "comparison.mp4")
    assert full["nb_read_frames"] == str(73 * 4) and full["r_frame_rate"] == "25/1"
    assert full["width"] == 2 * SIZE[0]
    first, second = _decode(out / "comparison.mp4", 0), _decode(out / "comparison.mp4", 1)
    assert first[:LABEL_BAND, : SIZE[0]].max() > 200 and first[:LABEL_BAND, SIZE[0] :].max() > 200
    assert _near(first[LABEL_BAND + 100, 80], BEFORE)
    assert _near(first[LABEL_BAND + 100, SIZE[0] + 80], AFTER)
    number = (slice(LABEL_BAND, LABEL_BAND + 20), slice(0, 30))
    assert not np.array_equal(first[number], second[number])
    crop = _probe(out / "comparison-crop.mp4")
    assert (crop["width"], crop["height"]) == (2 * CROP[2], LABEL_BAND + CROP[3])
    assert crop["nb_read_frames"] == str(73 * 4) and crop["r_frame_rate"] == "25/1"
    slow = _probe(out / "slow" / "comparison-slow.mp4")
    assert slow["r_frame_rate"] == "5/1"
    assert "VIS-AC7 slow:" in capsys.readouterr().out


def test_crop_override_changes_size(review, renderer, monkeypatch):
    monkeypatch.setattr(review, "CANDIDATES", {})
    out = review.vis_ac7(crop=(0, 0, 40, 30))
    crop = _probe(out / "comparison-crop.mp4")
    assert (crop["width"], crop["height"]) == (80, LABEL_BAND + 30)


def test_slow_failure_keeps_full_and_crop(review, renderer, monkeypatch, capsys):
    import lapse.export

    real = lapse.export.encode_comparison

    def flaky(versions, **kwargs):
        if kwargs["slow_factor"] == 5:
            raise ExportError(1, "boom")
        return real(versions, **kwargs)

    monkeypatch.setattr(lapse.export, "encode_comparison", flaky)
    out = review.vis_ac7()
    assert (out / "comparison.mp4").is_file() and (out / "comparison-crop.mp4").is_file()
    assert "slow version failed" in capsys.readouterr().out


def test_candidate_adds_a_third_column(review, renderer, monkeypatch):
    monkeypatch.setattr(review, "CANDIDATES", {})

    def third(project, stems):
        folder = project / "third"
        folder.mkdir()
        paths = []
        for stem in stems:
            Image.new("RGB", SIZE, THIRD).save(folder / f"{stem}.jpg", quality=100)
            paths.append(folder / f"{stem}.jpg")
        return paths

    out = review.vis_ac7()
    assert _probe(out / "comparison.mp4")["width"] == 2 * SIZE[0]
    monkeypatch.setitem(review.CANDIDATES, "候选", third)
    out = review.vis_ac7()
    assert _probe(out / "comparison.mp4")["width"] == 3 * SIZE[0]
    frame = _decode(out / "comparison.mp4", 0)
    assert frame[:LABEL_BAND, 2 * SIZE[0] :].max() > 200
    assert _near(frame[LABEL_BAND + 100, 2 * SIZE[0] + 80], THIRD)


def test_project_option(review, renderer, tmp_path):
    project = tmp_path / "mine"
    out = review.vis_ac7(project=project)
    assert renderer[0].project == project.resolve()
    assert out == project.resolve() / "comparison"
    assert (out / "comparison.mp4").is_file()


def test_incomplete_or_missing_frames_csv(review, tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    with pytest.raises(SystemExit, match="frames.csv is missing"):
        review.vis_ac7_compare(project, CROP, {}, tmp_path / "out")
    _write_project(project, positions=range(260))
    with pytest.raises(SystemExit, match="lacks positions 225 to 297"):
        review.vis_ac7_compare(project, CROP, {}, tmp_path / "out")


def test_crop_outside_frame_is_a_clear_error(review, renderer, tmp_path):
    with pytest.raises(SystemExit, match="cannot encode"):
        review.vis_ac7(crop=(0, 0, 500, 500))


def test_default_crop_is_full_width_bottom_third(review):
    assert review._vis_ac7_default_crop((1280, 1920)) == (0, 1280, 1280, 640)
    assert review._vis_ac7_default_crop((2560, 3840)) == (0, 2560, 2560, 1280)
    assert review._vis_ac7_default_crop(SIZE) == CROP


def test_project_option_restores_export_settings(review, monkeypatch, tmp_path):
    from lapse import project as project_store

    (tmp_path / "footage").mkdir()
    project_dir = tmp_path / "mine"
    created = project_store.create(project_dir, tmp_path / "footage")
    created.export.output = str(tmp_path / "mine.mp4")
    created.export.apply_deflicker = False
    project_store.save(project_dir, created)
    outputs = []

    def fake(options, *args, **kwargs):
        outputs.append(options.output)
        _write_project(options.project)
        opened = project_store.open_project(options.project).project
        opened.export.output = str(options.output)
        opened.export.apply_deflicker = True
        project_store.save(options.project, opened)

    monkeypatch.setattr("lapse.headless.run_headless", fake)
    out = review.vis_ac7(project=project_dir)
    assert outputs == [out / "vis-ac7.mp4"]
    export = project_store.open_project(project_dir).project.export
    assert export.output == str(tmp_path / "mine.mp4")
    assert export.apply_deflicker is False


def test_project_option_restores_export_settings_when_the_run_fails(review, monkeypatch, tmp_path):
    from lapse import project as project_store

    (tmp_path / "footage").mkdir()
    project_dir = tmp_path / "mine"
    created = project_store.create(project_dir, tmp_path / "footage")
    created.export.output = str(tmp_path / "mine.mp4")
    created.export.apply_deflicker = False
    project_store.save(project_dir, created)

    def fake(options, *args, **kwargs):
        _write_project(options.project)
        opened = project_store.open_project(options.project).project
        opened.export.output = str(options.output)
        opened.export.apply_deflicker = True
        project_store.save(options.project, opened)
        raise KeyboardInterrupt

    monkeypatch.setattr("lapse.headless.run_headless", fake)
    with pytest.raises(KeyboardInterrupt):
        review.vis_ac7(project=project_dir)
    export = project_store.open_project(project_dir).project.export
    assert export.output == str(tmp_path / "mine.mp4")
    assert export.apply_deflicker is False


def test_project_option_raises_when_restore_fails_after_a_good_run(review, monkeypatch, tmp_path):
    from lapse import project as project_store

    (tmp_path / "footage").mkdir()
    project_dir = tmp_path / "mine"
    project_store.save(project_dir, project_store.create(project_dir, tmp_path / "footage"))

    def boom(*args, **kwargs):
        raise OSError("disk full")

    def fake(options, *args, **kwargs):
        _write_project(options.project)
        monkeypatch.setattr(project_store, "save", boom)

    monkeypatch.setattr("lapse.headless.run_headless", fake)
    with pytest.raises(OSError, match="disk full"):
        review.vis_ac7(project=project_dir)


def _gradient(offset=0.0, size=(96, 64)):
    """Horizontal gradient, grey level 0..255 across the width, plus `offset` in the band."""
    row = np.linspace(0, 255, size[0])
    return np.tile(row, (size[1], 1)), offset


def _save_gray(path, y):
    rgb = np.repeat(np.clip(np.rint(y), 0, 255).astype(np.uint8)[..., None], 3, axis=2)
    Image.fromarray(rgb, "RGB").save(path, quality=100, subsampling=0)


def _ac14_project(project, raise_by=0.0, positions=range(225, 298)):
    for folder in ("preview", "render/lut"):
        (project / folder).mkdir(parents=True, exist_ok=True)
    lines = ["position,file"]
    for position in positions:
        lines.append(f"{position},{_name(position)}.jpg")
        y = _gradient()[0]
        for folder in ("render", "render/lut"):
            _save_gray(project / folder / f"{_name(position)}.jpg", y)
        raised = y.copy()
        if position % 2:
            raised[(y >= 64) & (y < 96)] += raise_by
        _save_gray(project / "preview" / f"{_name(position)}.jpg", raised)
    (project / "frames.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _rows(project):
    import csv

    path = project / "comparison" / "vis-ac14.csv"
    return list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))


def test_ac14_isolates_the_preview_band(review, tmp_path, capsys):
    project = tmp_path / "p"
    _ac14_project(project, raise_by=20)
    out = review.main(["VIS-AC14", "--project", str(project)])
    assert out == 0
    rows = _rows(project)
    assert list(rows[0]) == ["position", "file", "source", "band", "value", "deviation"]
    assert {r["source"] for r in rows} == {"preview", "export", "export_lut"}
    assert {int(r["band"]) for r in rows} == set(range(1, 8))
    # Every position x source x band row is there; range ends have no deviation.
    assert len(rows) == 73 * 3 * 7
    expected = np.log2(80 + 20 + 1) - np.log2(80 + 1)
    tolerance = 0.05  # EV: the band's mean Y moves a little with JPEG and the band edges
    for r in rows:
        position = int(r["position"])
        if r["deviation"] == "":
            assert position in (225, 297) or r["value"] == ""
            continue
        dev = float(r["deviation"])
        if r["source"] == "preview" and int(r["band"]) == 2:
            sign = 1 if position % 2 else -1
            assert dev == pytest.approx(sign * expected, abs=tolerance)
        else:
            assert dev == pytest.approx(0, abs=1e-6)
    # Band 2 (Y 64-95) exists for the export frames; a band they lack stays empty everywhere.
    assert all(r["value"] != "" for r in rows if r["band"] == "2")
    assert all(r["deviation"] == "" for r in rows if r["position"] in ("225", "297"))
    printed = capsys.readouterr().out
    for source in ("preview", "export", "export_lut"):
        for band in range(1, 8):
            line = [ln for ln in printed.splitlines() if f"{source} band {band} " in ln]
            assert len(line) == 1 and line[0].count(": ") == 6  # label colon plus 5 frames
    assert "vis-ac14.csv" in printed


def test_ac14_bands_follow_the_export_frames(review, tmp_path):
    project = tmp_path / "p"
    _ac14_project(project)
    for position in range(225, 298):  # previews all black: no band of their own
        _save_gray(project / "preview" / f"{_name(position)}.jpg", np.zeros((64, 96)))
    review.vis_ac14(project=project)
    rows = _rows(project)
    previews = [r for r in rows if r["source"] == "preview" and r["band"] == "3"]
    assert previews and all(r["value"] == "0.000000" for r in previews)


def test_ac14_small_band_is_empty(review, tmp_path):
    project = tmp_path / "p"
    _ac14_project(project)
    for position in range(225, 298):  # export frames: only Y 0-31 and 224-255 (bands 0 and 7)
        y = np.where(_gradient()[0] < 128, 10.0, 240.0)
        _save_gray(project / "render" / f"{_name(position)}.jpg", y)
    review.vis_ac14(project=project, frames=(225, 240))
    rows = _rows(project)
    assert len(rows) == 16 * 3 * 7
    band = {int(r["band"]): r for r in rows if r["source"] == "export" and r["position"] == "230"}
    assert band[1]["value"] == "" and band[4]["value"] == "" and band[7]["value"] != ""


def test_ac14_frames_option_and_errors(review, tmp_path, capsys):
    assert review.main(["UI-AC11", "--frames", "1,2"]) == 2
    assert "UI-AC11 takes no --frames." in capsys.readouterr().out
    with pytest.raises(SystemExit, match="needs --project"):
        review.main(["VIS-AC14"])
    with pytest.raises(SystemExit, match="frames.csv is missing"):
        review.main(["VIS-AC14", "--project", str(tmp_path / "none")])
    project = tmp_path / "p"
    _ac14_project(project, positions=range(225, 230))
    assert review.main(["VIS-AC14", "--project", str(project), "--frames", "226,228"]) == 0
    assert {int(r["position"]) for r in _rows(project)} == {226, 227, 228}
    (project / "render" / f"{_name(227)}.jpg").unlink()
    with pytest.raises(SystemExit, match=f"{_name(227)}.jpg is missing"):
        review.vis_ac14(project=project, frames=(225, 229))
    assert review.main(["VIS-AC14", "--frames", "5"]) == 2


def test_ac14_shape_mismatch(review, tmp_path):
    project = tmp_path / "p"
    _ac14_project(project, positions=range(225, 228))
    _save_gray(project / "preview" / f"{_name(226)}.jpg", np.zeros((32, 48)))
    with pytest.raises(SystemExit, match="preview frame of position 226"):
        review.vis_ac14(project=project, frames=(225, 227))


def _export_project(project, size=(1200, 700), flicker=None):
    """298 export frames of `size`; `flicker` maps a position to a grey-level offset."""
    (project / "render").mkdir(parents=True)
    lines = ["position,file"]
    ramp = np.linspace(20, 230, size[0])
    for position in range(298):
        lines.append(f"{position},{_name(position)}.jpg")
        y = np.tile(ramp, (size[1], 1)) + (flicker or {}).get(position, 0)
        _save_gray(project / "render" / f"{_name(position)}.jpg", y)
    (project / "frames.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_candidate_registered_and_fits_on_960_copies(review, tmp_path, monkeypatch):
    assert "导出帧拟合" in review.CANDIDATES
    import lapse.core.visual as visual

    project = tmp_path / "p"
    _export_project(project, flicker={260: 12})
    real = visual.fit_lut
    shapes = []

    def spy(window, k, *args, **kwargs):
        shapes.extend(f.shape for f in window)
        return real(window, k, *args, **kwargs)

    monkeypatch.setattr(visual, "fit_lut", spy)
    stems = review._vis_ac7_frames(project)
    paths = review.CANDIDATES["导出帧拟合"](project, stems)
    assert len(paths) == 73 and all(
        p.parent == project / "render" / "lut-export-fit" for p in paths
    )
    assert len(list((project / "render" / "lut-export-fit").glob("*.jpg"))) == 73
    assert shapes and all(max(s[:2]) == 960 for s in shapes)
    with Image.open(paths[0]) as im:
        assert im.size == (1200, 700)

    # Frame 260 carries +12 against its neighbours; the fit pulls it back towards them.
    def mean(position, folder):
        with Image.open(project / folder / f"{_name(position)}.jpg") as im:
            return np.asarray(im, float).mean()

    assert abs(mean(260, "render") - mean(259, "render")) > 10
    gap = abs(mean(260, "render/lut-export-fit") - mean(259, "render/lut-export-fit"))
    assert gap < 4
    assert not (project / "render" / "lut").exists()


def test_default_candidate_makes_a_third_column(review, renderer):
    out = review.vis_ac7()
    assert _probe(out / "comparison.mp4")["width"] == 3 * SIZE[0]
    frame = _decode(out / "comparison.mp4", 0)
    assert frame[:LABEL_BAND, 2 * SIZE[0] :].max() > 200


def test_ac8_registered_needs_footage_and_takes_no_crop(review, monkeypatch, tmp_path, capsys):
    """VIS-AC12: the VIS-AC8 recipe is registered."""
    assert "VIS-AC8" in review.RECIPES
    assert review.main(["NOPE"]) == 1
    assert "VIS-AC8" in capsys.readouterr().out
    assert review.main(["VIS-AC8", "--crop", "0,0,10,10"]) == 2
    assert "VIS-AC8 takes no --crop." in capsys.readouterr().out
    assert review.main(["VIS-AC8", "--frames", "0,5"]) == 2
    monkeypatch.setenv("LAPSE_FOOTAGE_SKYTREE_SUNRISE", "")
    with pytest.raises(SystemExit, match="VIS-AC8 needs LAPSE_FOOTAGE_SKYTREE_SUNRISE"):
        review.main(["VIS-AC8"])
    assert list((tmp_path / "tmp").iterdir()) == []


def test_ac8_full_clip_video(review, renderer, tmp_path, monkeypatch, capsys):
    """VIS-AC12: its video, side by side."""
    import lapse.export

    seen = []
    real = lapse.export.encode_comparison

    def spy(versions, **kwargs):
        seen.append((versions, kwargs))
        return real(versions, **kwargs)

    monkeypatch.setattr(lapse.export, "encode_comparison", spy)
    out = review.vis_ac8()
    assert len(renderer) == 1
    assert renderer[0].clip_range == (0, 297) and renderer[0].deflicker == "on"
    assert out.name == "vis-ac8" and out.parent.parent.parent == tmp_path / "tmp"
    assert sorted(p.name for p in out.iterdir()) == ["comparison.mp4"]
    assert len(seen) == 1
    versions, kwargs = seen[0]
    assert [name for name, _ in versions] == ["去闪前", "去闪后"]
    expected = [f"{_name(p)}.jpg" for p in range(298)]
    for _, paths in versions:
        assert [Path(p).name for p in paths] == expected
    assert kwargs["fps"] == 25 and kwargs["crop"] is None and kwargs["slow_factor"] is None
    video = out / "comparison.mp4"
    info = _probe(video)
    assert info["r_frame_rate"] == "25/1" and info["nb_read_frames"] == str(298 * 4)
    assert info["width"] == 2 * SIZE[0]
    first, second = _decode(video, 0), _decode(video, 1)
    assert first[:LABEL_BAND, : SIZE[0]].max() > 200 and first[:LABEL_BAND, SIZE[0] :].max() > 200
    assert _near(first[LABEL_BAND + 100, 80], BEFORE)
    assert _near(first[LABEL_BAND + 100, SIZE[0] + 80], AFTER)
    number = (slice(LABEL_BAND, LABEL_BAND + 20), slice(0, 30))
    right = (slice(LABEL_BAND, LABEL_BAND + 20), slice(SIZE[0], SIZE[0] + 30))
    assert not np.array_equal(first[number], second[number])
    assert not np.array_equal(first[right], second[right])
    # the second loop restarts at frame 1: video frame 298 is closer to frame 0 than to frame 297
    # (float maths, mean over the number area, so lossy encodes and uint8 wrap do not matter)

    def distance(a, b):
        return np.abs(a[number].astype(float) - b[number].astype(float)).mean()

    again, last = _decode(video, 298), _decode(video, 297)
    assert distance(again, first) < distance(again, last)
    assert f"VIS-AC8 full: {video}" in capsys.readouterr().out


def test_ac8_project_option(review, renderer, tmp_path):
    project = tmp_path / "mine"
    out = review.vis_ac8(project=project)
    assert out == project.resolve() / "comparison" / "vis-ac8"
    assert (out / "comparison.mp4").is_file()


def test_ac8_project_option_restores_export_settings(review, monkeypatch, tmp_path):
    from lapse import project as project_store

    (tmp_path / "footage").mkdir()
    project_dir = tmp_path / "mine"
    created = project_store.create(project_dir, tmp_path / "footage")
    created.export.output = str(tmp_path / "mine.mp4")
    created.export.apply_deflicker = False
    project_store.save(project_dir, created)
    fail = []

    def fake(options, *args, **kwargs):
        _write_project(options.project)
        opened = project_store.open_project(options.project).project
        opened.export.output = str(options.output)
        opened.export.apply_deflicker = True
        project_store.save(options.project, opened)
        if fail:
            raise KeyboardInterrupt
        assert options.output == project_dir.resolve() / "comparison" / "vis-ac8.mp4"

    monkeypatch.setattr("lapse.headless.run_headless", fake)
    for failing in (False, True):
        fail[:] = [True] if failing else []
        if failing:
            with pytest.raises(KeyboardInterrupt):
                review.vis_ac8(project=project_dir)
        else:
            review.vis_ac8(project=project_dir)
        export = project_store.open_project(project_dir).project.export
        assert export.output == str(tmp_path / "mine.mp4")
        assert export.apply_deflicker is False


def test_ac8_missing_frames_csv_or_lut_frame(review, renderer, monkeypatch, tmp_path):
    def no_csv(options, *args, **kwargs):
        return 0

    monkeypatch.setattr("lapse.headless.run_headless", no_csv)
    with pytest.raises(SystemExit, match="^VIS-AC8: .*frames.csv is missing"):
        review.vis_ac8()

    def missing_lut(options, *args, **kwargs):
        _write_project(options.project)
        (options.project / "render" / "lut" / f"{_name(100)}.jpg").unlink()

    monkeypatch.setattr("lapse.headless.run_headless", missing_lut)
    with pytest.raises(SystemExit, match="^VIS-AC8: .*is missing"):
        review.vis_ac8()

    def gap(options, *args, **kwargs):
        _write_project(options.project, positions=[p for p in range(298) if p != 5])

    monkeypatch.setattr("lapse.headless.run_headless", gap)
    with pytest.raises(SystemExit, match="^VIS-AC8: frames.csv lacks positions 0 to 297"):
        review.vis_ac8()
