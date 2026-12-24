# ruff: noqa: E501, F811  (whole-sentence error texts; the fixture is imported and then named)
"""The window's notices for the failures of the step 3 preparation and the profile (UI-R11): each
new error type shows its own text, only the busy one says a re-run can help, no notice names
0.21.1, and the key frame stage of step 4 carries them too."""

import pytest

from lapse.fixed_look import LookError
from lapse.headless import StepFailed
from lapse.i18n import t
from lapse.lc_migrate import LibraryMigrationError
from lapse.lightcraft import (
    EXPECTED_VERSION,
    LibraryBusyError,
    LightCraftCommandError,
    LightCraftFormatError,
    LightCraftUnsupported,
)
from lapse.render import render_version
from lapse.ui_session import failure_notice, key_frames_notice, lightcraft_failure
from tests.test_lc_version import old_library  # noqa: F401

RETRY = "可以再运行一次"
ERRORS = [
    (
        LightCraftUnsupported(
            "检测到 LightCraft 0.21.1。Lapse 需要 0.23.0 或更新的版本，请升级 LightCraft。"
        ),
        True,
    ),
    (
        LibraryBusyError(
            "资料库 D:\\p\\lightcraft-library 已经被 lightcraft-cli 0.23.0 (process 7) 打开，没有继续。"
        ),
        False,
    ),
    (
        LibraryMigrationError(
            "关键帧 DSC0004.ARW 迁移后 process 不是 19。迁移前的资料库备份在 D:\\p\\b，没有继续读回。"
        ),
        True,
    ),
    (
        LookError(
            f"固定相机配置：机型 ILCE：探测帧里没有一张拟合完整的可以当参考帧。{t('look.hint')}"
        ),
        True,
    ),
]


@pytest.mark.parametrize(("error", "no_retry"), ERRORS)
def test_each_new_error_type_shows_its_own_text(error, no_retry):
    own = str(error).replace(t("look.hint"), "").rstrip()
    for step in (3, 4):
        notice = failure_notice(error, step, None)
        assert own in notice["text"] and notice["title"]
        assert "0.21.1" not in notice["title"] + notice["text"] or isinstance(
            error, LightCraftUnsupported
        )
        assert ("--no-fixed-look" in notice["text"]) is False
        assert (RETRY in notice["text"]) is (not no_retry)
        # wrapped in a step failure, as the task body sees it
        wrapped = StepFailed(step, "读回", error)
        assert failure_notice(wrapped, step, None)["text"] == notice["text"]


@pytest.mark.parametrize(("error", "no_retry"), ERRORS)
def test_the_key_frame_stage_of_step_4_carries_the_texts_too(error, no_retry):
    own = str(error).replace(t("look.hint"), "").rstrip()
    notice = key_frames_notice(error, None)
    assert own.rstrip("。") in notice["text"] and notice["title"] == "关键帧图片没有生成"


def test_the_format_notice_names_the_supported_version_not_0_21_1():
    notice = failure_notice(LightCraftFormatError("x"), 3, None)
    assert EXPECTED_VERSION in notice["text"] and "0.21.1" not in notice["text"]
    assert lightcraft_failure(LightCraftCommandError("y")) is not None


def test_the_titles_are_short_chinese_phrases_without_english():
    for error, _ in ERRORS:
        title, _text = lightcraft_failure(error)
        assert 0 < len(title) <= 12 and not any(c.isascii() and c.isalpha() for c in title)


def test_the_window_step_3_with_an_old_lightcraft_shows_the_upgrade_text(
    old_library, tmp_path, monkeypatch
):
    from tests.test_step3 import window_step3

    old_library.version = "0.21.1"
    with pytest.raises(LightCraftUnsupported) as raised:
        window_step3(old_library, tmp_path, monkeypatch, ("DSC0004.ARW",))
    notice = failure_notice(raised.value, 3, None)
    assert "请升级" in notice["text"] and "未配置" not in notice["text"]


def test_the_render_version_token_has_one_public_function():
    assert render_version("0.23.0", 1568) == "0.23.0 lenses=1568"
    assert render_version("0.23.0", None) == "0.23.0"
    assert render_version(None, 5) is None


@pytest.mark.parametrize(
    "text", ["图库 x 已被另一个程序打开。", "图库 x 已被另一个程序打开", "busy."]
)
def test_the_busy_notice_does_not_depend_on_how_the_error_text_ends(text):
    title, shown = lightcraft_failure(LibraryBusyError(text))
    assert shown.count("。") == 1 and shown.endswith("关掉占用它的程序后可以再运行一次")
    assert "。。" not in shown and "。关掉" in shown


LOOK_ERRORS = {
    "look.no_curve": {"model": "ILCE"},
    "look.no_dng": {"model": "ILCE", "file": "F.ARW"},
    "look.no_model": {"file": "F.ARW"},
    "look.no_reference": {"model": "ILCE"},
    "look.probe_failed": {"model": "ILCE", "file": "F.ARW", "code": 1},
    "look.probe_format": {"model": "ILCE", "file": "F.ARW", "detail": "x"},
    "look.tag_missing": {"model": "ILCE", "file": "F.ARW", "detail": "x"},
    "look.wb_relative": {"file": "F.ARW"},
}


@pytest.mark.parametrize("code", ["zh", "en"])
def test_the_window_text_of_a_look_error_has_no_command_line_switch_the_command_line_keeps_it(code):
    """Every text of an error that carries the `--no-fixed-look` sentence (the ids above are
    all the `look.*` texts that have it, checked against the table), alone and inside the step
    failure the window gets: the window's text lacks the switch, `str` (the command line) has it."""
    from lapse import i18n
    from lapse.ui_session import window_text

    i18n.set_language(code)
    try:
        table = {
            k for k, v in i18n._table(code).items() if k.startswith("look.") and t("look.hint") in v
        }
        assert table == set(LOOK_ERRORS) | {"look.hint"}
        for key, params in LOOK_ERRORS.items():
            error = LookError(t(key, **params))
            for shown in (error, StepFailed(3, "x", error)):
                assert "--no-fixed-look" in str(shown)
                text = window_text(shown)
                assert "--" not in text and t("look.hint") not in text
                assert text.rstrip() == text
            assert window_text(error) == str(error).replace(t("look.hint"), "").rstrip()
        # nothing else changes
        assert window_text(ValueError("a b")) == "a b"
    finally:
        i18n.reset()


@pytest.mark.parametrize("code", ["zh", "en"])
def test_the_window_text_of_a_needs_remeter_error_has_no_switch_the_command_line_keeps_it(code):
    """`NeedsRemeter` reaches the window when a step runs on a project that stores a region and has
    no usable metering grid (`headless` -> `effective_lum`): the failed text and the notice."""
    from lapse import i18n
    from lapse.sequence_cache import NeedsRemeter
    from lapse.ui_session import window_text

    i18n.set_language(code)
    try:
        error = NeedsRemeter(t("cache.grid_missing"))
        for shown in (error, StepFailed(1, "x", error)):
            assert "--remeter" in str(shown)
            text = window_text(shown)
            assert "--" not in text and t("cache.grid_missing") in text
        notice = failure_notice(StepFailed(1, "x", error), 1, None)
        assert "--remeter" not in notice["text"] and t("cache.grid_missing") in notice["text"]
        # the window has the key for it (UI-R25 item 4): the same title and key as `remeter_notice`
        assert notice["title"] == t("region.remeter.title")
        assert notice["action"] == {"label": t("region.remeter.label"), "key": "remeter"}
        assert failure_notice(error, 1, None)["action"]["key"] == "remeter"
    finally:
        i18n.reset()
