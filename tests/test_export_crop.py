"""The film's aspect ratio and crop position (EXP-AC12, EXP-AC13, #290)."""

import json
import shutil
import subprocess
from dataclasses import astuple, replace

import numpy as np
import pytest
from PIL import Image

from lapse import export, guard
from lapse.core.crop import (
    ASPECTS,
    crop_rect,
    cropped_in_lightcraft,
    film_size,
    render_long_edge,
)
from lapse.core.export_settings import ExportSettingsError, update_export_settings
from lapse.core.project import ExportSettings, Project, from_dict, to_dict
from lapse.export import encode_mp4, find_ffmpeg, output_size
from lapse.mcp_server import _check_values
from lapse.project import save
from lapse.render import render_export_frames
from lapse.ui_state import output_range
from tests.test_export_dialog import CONFIG, dialog, fresh, made, session_for  # noqa: F401
from tests.test_fallback_render import Stand
from tests.test_fallback_render import make as fallback_make
from tests.test_render import Runner, build, env  # noqa: F401
from tests.test_render_export import option

HD, UHD = (1920, 1080), (3840, 2160)
LANDSCAPE, PORTRAIT = (1920, 1280), (1280, 1920)
FILMS = [
    (LANDSCAPE, "auto", (1920, 1080), (3840, 2160)),
    (LANDSCAPE, "16:9", (1920, 1080), (3840, 2160)),
    (LANDSCAPE, "9:16", (1080, 1920), (2160, 3840)),
    (LANDSCAPE, "1:1", (1080, 1080), (2160, 2160)),
    (LANDSCAPE, "original", (1620, 1080), (3240, 2160)),
    (PORTRAIT, "auto", (1080, 1920), (2160, 3840)),
    (PORTRAIT, "16:9", (1920, 1080), (3840, 2160)),
    (PORTRAIT, "9:16", (1080, 1920), (2160, 3840)),
    (PORTRAIT, "1:1", (1080, 1080), (2160, 2160)),
    (PORTRAIT, "original", (1080, 1620), (2160, 3240)),
]
COLOURS = {(0.5, 0.5): (255, 0, 0), (0.1, 0.1): (0, 255, 0), (0.9, 0.9): (0, 0, 255)}
SIDE = 40


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "footage").mkdir()
    guard.init([tmp_path / "footage"])
    return tmp_path


def probe(path):
    entries = "stream=width,height,sample_aspect_ratio"
    args = [shutil.which("ffprobe"), "-v", "error", "-show_entries", entries, "-of", "json", path]
    stream = json.loads(subprocess.run(args, capture_output=True, check=True).stdout)["streams"][0]
    return stream["width"], stream["height"], stream["sample_aspect_ratio"]


def first_frame(path, size):
    args = [find_ffmpeg(), "-loglevel", "error", "-i", path, "-frames:v", "1"]
    args += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(args, capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    return np.frombuffer(raw, np.uint8).reshape(size[1], size[0], 3).astype(int)


@pytest.mark.parametrize(("frame", "aspect", "hd", "uhd"), FILMS)
def test_every_format_has_its_even_size_in_the_file(folder, frame, aspect, hd, uhd):
    photo = folder / "a.jpg"
    Image.new("RGB", frame, (90, 90, 90)).save(photo)
    for preset, size in ((HD, hd), (UHD, uhd)):
        assert output_size(photo, preset, aspect) == size
        assert size[0] % 2 == size[1] % 2 == 0
        film = encode_mp4([photo], folder / "x.mp4", width=size[0], height=size[1], fps=25, crf=28)
        assert probe(film) == (*size, "1:1")


def test_a_film_in_the_original_shape_is_even_and_inside_the_preset():
    for frame in (
        (1920, 1283),
        (1919, 1280),
        (1283, 1920),
        (1920, 731),
        (1000, 1000),
        (7008, 4672),
    ):
        for preset in (HD, UHD):
            size = film_size(frame, preset, "original")
            assert size[0] % 2 == size[1] % 2 == 0
            assert max(size) <= preset[0] and min(size) <= preset[1]
            assert min(crop_rect(frame, size, 0.5)[2:]) > 0.998  # a pixel or two at the most


@pytest.mark.parametrize("position", [0, 0.3, 1])
@pytest.mark.parametrize("aspect", ["16:9", "9:16", "1:1", "original"])
@pytest.mark.parametrize("frame", [LANDSCAPE, PORTRAIT])
def test_the_frame_the_dialog_shows_is_what_the_film_keeps(folder, frame, aspect, position):
    settings = ExportSettings(aspect=aspect, crop_position=position)
    shown = output_range(frame, settings)
    rect = {"x0": 0, "y0": 0, "x1": 1, "y1": 1} if shown is None else shown[1]
    kept = rect["x1"] - rect["x0"], rect["y1"] - rect["y0"]
    image = Image.new("RGB", frame, (128, 128, 128))
    centres = {}
    for (u, v), colour in COLOURS.items():
        x = round((rect["x0"] + u * kept[0]) * frame[0]) - SIDE // 2
        y = round((rect["y0"] + v * kept[1]) * frame[1]) - SIDE // 2
        image.paste(colour, (x, y, x + SIDE, y + SIDE))
        centres[colour] = x + SIDE / 2, y + SIDE / 2
    photo = folder / "a.jpg"
    image.save(photo, quality=95, subsampling=0)
    width, height = output_size(photo, HD, aspect)
    film = encode_mp4(
        [photo], folder / "x.mp4", width=width, height=height, fps=25, crf=12, position=position
    )
    rgb = first_frame(film, (width, height))
    scale = width / (kept[0] * frame[0])
    for colour, (x, y) in centres.items():
        ys, xs = np.nonzero(np.abs(rgb - colour).max(axis=-1) < 90)
        assert xs.mean() + 0.5 == pytest.approx((x - rect["x0"] * frame[0]) * scale, abs=2)
        assert ys.mean() + 0.5 == pytest.approx((y - rect["y0"] * frame[1]) * scale, abs=2)
        assert np.ptp(xs) == pytest.approx(np.ptp(ys), abs=2)  # not stretched


def test_the_default_film_is_the_one_ffmpeg_centred_before(folder, monkeypatch):
    """Also with frames of different sizes: a crop in LightCraft may change between key frames."""
    photos = []
    for i, size in enumerate([(1920, 1280), (1920, 1400), (1500, 1920), (1921, 1281)]):
        y, x = np.mgrid[0 : size[1], 0 : size[0]]
        rgb = np.stack([x * 3 + i, y * 5, x ^ y], -1) % 256
        photos.append(folder / f"{i}.jpg")
        Image.fromarray(rgb.astype(np.uint8)).save(photos[-1], quality=95)
    new = encode_mp4(photos, folder / "new.mp4", width=1920, height=1080, fps=25, crf=18)
    real = export.run
    filters = []

    def centred(args, **kwargs):
        args = list(args)
        at = args.index("-vf") + 1
        args[at] = args[at].replace(":(iw-ow)*0.5:(ih-oh)*0.5", "")
        filters.append(args[at])
        return real(args, **kwargs)

    monkeypatch.setattr(export, "run", centred)
    old = encode_mp4(photos, folder / "old.mp4", width=1920, height=1080, fps=25, crf=18)
    assert "crop=1920:1080,setsar=1," in filters[0]
    assert new.read_bytes() == old.read_bytes()


def test_only_a_film_across_the_frame_is_rendered_larger(env):  # noqa: F811
    _, proj = env
    for preset, larger in ((HD, 2880), (UHD, 5760)):
        for frame, across in ((LANDSCAPE, "9:16"), (PORTRAIT, "16:9")):
            for aspect in ASPECTS:
                want = larger if aspect == across else preset[0]
                assert render_long_edge(frame, preset, aspect) == want
    # the shape comes from the first frame's preview; without one the preset's long edge is used
    project, frames = build(env)
    update_export_settings(project, aspect="9:16")
    for preview, size in ((None, "1920"), ((960, 640), "2880")):
        if preview is not None:
            (proj / "preview").mkdir()
            Image.new("RGB", preview).save(proj / "preview" / f"{frames[0].file[:-4]}.jpg")
        runner = Runner()
        render_export_frames(proj, project, frames, runner=runner)
        assert {option(call, "--size") for call in runner.render_calls()} == {size}


def test_the_fallback_engine_renders_at_the_same_size(tmp_path):
    from lapse.fallback_render import render_fallback_export_frames

    footage, proj = tmp_path / "footage", tmp_path / "proj"
    footage.mkdir()
    (proj / "cache" / "browse").mkdir(parents=True)
    project, frames = fallback_make(footage, n=1)
    guard.init([footage])
    project.export = replace(project.export, engine="fallback", aspect="9:16")
    Image.new("RGB", (960, 640)).save(proj / "cache" / "browse" / f"{frames[0].file[:-4]}.jpg")
    stand = Stand()
    render_fallback_export_frames(proj, project, frames, decoder=stand.decoder)
    assert [size for _, size in stand.calls] == [2880]


# Settings ------------------------------------------------------------------------------------


def test_the_settings_are_checked_kept_and_make_no_step_stale():
    p = Project(footage="footage")
    assert (p.export.aspect, p.export.crop_position) == ("auto", 0.5)
    for step in range(1, 8):
        p.workflow.complete(step)
    update_export_settings(p, aspect="1:1", crop_position=0.25)
    assert p.workflow.stale_steps() == set()
    assert from_dict(to_dict(p)).export == p.export
    for wrong in ({"aspect": "4:3"}, {"aspect": None}, {"crop_position": 1.1}):
        with pytest.raises(ExportSettingsError, match=next(iter(wrong))):
            update_export_settings(p, **wrong)
    for wrong in (-0.1, float("nan"), True, "0.5", None):
        with pytest.raises(ExportSettingsError, match="crop_position"):
            update_export_settings(p, crop_position=wrong)
    data = to_dict(p)
    del data["export"]["aspect"], data["export"]["crop_position"]  # an older project
    assert astuple(from_dict(data).export)[-2:] == ("auto", 0.5)


def test_the_mcp_tool_refuses_the_same_values():
    from mcp.server.mcpserver.exceptions import ToolError

    def check(aspect=None, position=None):
        _check_values(None, None, None, None, aspect, position, None, None, None, (1, 7))

    for aspect in ASPECTS:
        check(aspect, 0.0)
    for bad in (("4:3", None), (None, 1.5), (None, -0.5), (None, float("nan"))):
        with pytest.raises(ToolError, match="bad_args"):
            check(*bad)


# The dialog's state --------------------------------------------------------------------------


def test_the_dialog_state_follows_the_format_and_the_position():
    from lapse.ui_state import MonitorInput

    picture = MonitorInput("visual", {}, "a.jpg", (960, 640))
    p = fresh()
    shown = dialog(p, export_picture=picture, export_frame=(960, 640))
    options = [(o["value"], o["label"], o["selected"]) for o in shown["aspect"]["options"]]
    assert options == [
        ("16:9", "16:9", True),  # never chosen: the one that follows the photos
        ("9:16", "9:16", False),
        ("1:1", "1:1", False),
        ("original", "原比例", False),
    ]
    assert dialog(p, export_frame=(640, 960))["aspect"]["value"] == "9:16"
    assert shown["position"]["value"] == 0.5 and shown["position"]["text"] == "0.50"
    update_export_settings(p, aspect="9:16", crop_position=1)
    shown = dialog(p, export_picture=picture, export_frame=(960, 640))
    assert shown["size"]["text"] == "1080 × 1920"
    assert shown["footer"] == "H.264 · yuv420p · BT.709 · 裁成 9:16"
    label, crop = output_range((960, 640), p.export)
    assert label == "9:16 输出" and (crop["x1"], crop["y0"], crop["y1"]) == (1, 0, 1)
    update_export_settings(p, aspect="original")
    shown = dialog(p, export_picture=picture, export_frame=(960, 640))
    assert shown["size"]["text"] == "1620 × 1080" and shown["footer"].endswith("原比例")
    assert shown["position"]["text"] == ""
    assert shown["position"]["hint"] == "整个画面都保留，不用裁切。"
    shown = dialog(p)["position"]  # no picture at all
    assert (shown["image"], shown["hint"]) == (None, "") and shown["missing"].startswith("浏览图")


WHOLE = {"x0": 0.0, "x1": 1.0, "y0": 0.0, "y1": 1.0}
MOVES, STAYS = "拖动画框选择保留哪一部分，也可以用方向键。", "整个画面都保留，不用裁切。"
UNREAD = "在 LightCraft 里做的裁切，执行步骤 5 之后才会显示在这里。"


def lightcraft_crop(**change):
    crop = {"aspect": None, "flip_h": False, "flip_v": False}
    return {"crop": {**crop, "geometry": {"angle": 0.0, "rect": WHOLE | change}}}


@pytest.fixture
def cropped(made, tmp_path, monkeypatch):  # noqa: F811
    """A folder of six 3:2 photos, all cropped to 1:1 in LightCraft, whose clip range is frames 1
    to 4: every frame has a browse image, the clip range has previews too."""
    footage, project_dir = made
    project = Project(footage=footage, clip_range=(1, 4))
    project.keyframes = {"F1.ARW": lightcraft_crop(x0=0.3, x1=0.9, y0=0.1)}
    for step in (1, 2, 3, 4, 5):
        project.workflow.complete(step)
    lines = ["index,file,capture_time,shutter_s,aperture,iso,program,model,lum_ev"]
    guard.init([footage])
    for folder_name in ("cache/browse", "preview"):
        (project_dir / folder_name).mkdir(parents=True, exist_ok=True)
    for n in range(6):
        (footage / f"F{n}.ARW").write_bytes(b"")
        Image.new("RGB", (300, 200)).save(project_dir / "cache" / "browse" / f"F{n}.jpg")
        if 1 <= n <= 4:
            Image.new("RGB", (200, 200)).save(project_dir / "preview" / f"F{n}.jpg")
        lines.append(f"{n},F{n}.ARW,2026-01-01T10:00:0{n}.000,0.01,8.0,100,,,0.0")
    (project_dir / "cache" / "frames.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    save(project_dir, project)
    guard.reset()
    session = session_for(made, tmp_path, monkeypatch)
    assert session.set_frame(2) and session.open_export() and session.source == "browse"
    return session


def position_and_monitor(session):
    project = session.state(CONFIG)["project"]
    shown = project["export"]["position"]
    name = shown["image"].split("?")[0].split("/.lapse/")[1]
    return name, shown["crop"], shown["hint"], project["monitor"]


def test_the_dialog_shows_the_picture_the_film_is_made_from(cropped):
    """The browse image, which the monitor shows after opening a folder, has no LightCraft crop."""
    name, crop, hint, monitor = position_and_monitor(cropped)
    assert (name, hint) == ("preview/F2.jpg", MOVES)
    assert crop == output_range((200, 200), ExportSettings())[1]
    assert "/browse/" in monitor["image"] and (monitor["crop"], monitor["output"]) == (None, None)
    cropped.set_export_aspect("original")
    assert position_and_monitor(cropped)[:3] == ("preview/F2.jpg", None, STAYS)
    cropped.set_export_aspect("9:16")
    for frame, nearest in (
        (0, 1),
        (5, 4),
    ):  # the cursor outside the clip range: a frame of the film
        cropped.set_frame(frame)
        assert position_and_monitor(cropped)[0] == f"preview/F{nearest}.jpg"
    cropped.project.clip_range = None  # the film is every photo
    assert position_and_monitor(cropped)[0] == "cache/browse/F5.jpg"
    # the fallback engine renders the whole photo: its film is the browse image, never the preview
    cropped.set_export_engine("fallback")
    name, crop, hint, monitor = position_and_monitor(cropped)
    assert (name, hint) == ("cache/browse/F5.jpg", MOVES)
    assert crop == monitor["crop"] == output_range((300, 200), ExportSettings(aspect="9:16"))[1]
    cropped.set_source("visual")
    assert position_and_monitor(cropped)[3]["crop"] is None


def test_without_a_preview_the_dialog_says_what_the_picture_does_not_show(cropped):
    (cropped.project_dir / "preview" / "F2.jpg").unlink()
    name, crop, hint, _ = position_and_monitor(cropped)
    assert (name, crop) == ("cache/browse/F2.jpg", None)
    assert hint == "这些照片在 LightCraft 里裁过，执行步骤 5 之后才能在这里选裁切位置。"
    cropped.project.keyframes = {"F1.ARW": {}}  # not read back yet: a crop may or may not exist
    (cropped.project_dir / "preview" / "F1.jpg").unlink()
    name, crop, hint, monitor = position_and_monitor(cropped)
    assert name == "cache/browse/F2.jpg" and crop is not None and hint == MOVES + UNREAD
    assert monitor["crop"] == crop


def test_no_crop_frame_on_a_picture_of_another_shape_than_the_film(cropped):
    """An old preview beside the new key frame previews, or no preview of the film's first frame."""
    Image.new("RGB", (300, 200)).save(cropped.project_dir / "preview" / "F2.jpg")
    cropped.set_source("visual")
    name, crop, hint, monitor = position_and_monitor(cropped)
    assert (name, crop, monitor["crop"]) == ("preview/F2.jpg", None, None)
    assert hint == "这些照片在 LightCraft 里裁过，执行步骤 5 之后才能在这里选裁切位置。"


def test_a_crop_made_in_lightcraft_is_recognised():
    whole = lightcraft_crop()
    assert not cropped_in_lightcraft([{}, whole])
    turned = lightcraft_crop()
    turned["crop"]["geometry"]["angle"] = 1.5
    mirrored = {"crop": whole["crop"] | {"flip_h": True}}
    for one in (lightcraft_crop(x0=0.1, y0=0.1), turned, mirrored):  # the first keeps the 3:2 shape
        assert cropped_in_lightcraft([whole, one])
