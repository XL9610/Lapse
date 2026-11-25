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


def test_crop_override_changes_size(review, renderer):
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
