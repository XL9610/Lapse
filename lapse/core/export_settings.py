"""Validation of the export settings (EXP-R2). No Qt, no disk I/O.

`validate_export_settings` raises `ExportSettingsError` for an illegal value.
`update_export_settings` changes only the fields passed, all or nothing, and records the new
settings as the workflow's `EXPORT_SETTINGS` input (which makes no step stale).
"""

from dataclasses import replace
from typing import Any

from lapse.core.project import ExportSettings, Project
from lapse.core.workflow import Change, Status, Workflow

RESOLUTIONS = ((1920, 1080), (3840, 2160))
FRAME_RATES = (24, 25, 30)
CRF_LOW_QUALITY = 28
CRF_HIGH_QUALITY = 14
DEFAULT_CRF = 18
ENGINES = ("lightcraft", "fallback")

_NOT_PASSED: Any = object()


class ExportSettingsError(ValueError):
    """An export setting is not legal; the message names the field and the rejected value."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_export_settings(settings: ExportSettings, workflow: Workflow) -> None:
    """Raise `ExportSettingsError` unless every field of ``settings`` is legal (EXP-R2).

    A stored `apply_deflicker=True` is not checked against step 6: the choice is kept when the
    step goes stale. `update_export_settings` checks it when the value is being set.
    """
    size = settings.size
    if not isinstance(size, tuple) or size not in RESOLUTIONS:
        raise ExportSettingsError(f"size: {size!r} 不是可选分辨率 {RESOLUTIONS}")
    if not _is_int(settings.fps) or settings.fps not in FRAME_RATES:
        raise ExportSettingsError(f"fps: {settings.fps!r} 不在 {FRAME_RATES} 中")
    crf = settings.crf
    if not _is_int(crf) or not CRF_HIGH_QUALITY <= crf <= CRF_LOW_QUALITY:
        raise ExportSettingsError(
            f"crf: {crf!r} 不是 {CRF_HIGH_QUALITY} 到 {CRF_LOW_QUALITY} 的整数"
        )
    if not isinstance(settings.engine, str) or settings.engine not in ENGINES:
        raise ExportSettingsError(f"engine: {settings.engine!r} 不在 {ENGINES} 中")
    deflicker = settings.apply_deflicker
    if not isinstance(deflicker, bool):
        raise ExportSettingsError(f"apply_deflicker: {deflicker!r} 不是布尔值")
    if settings.output is not None and not isinstance(settings.output, str):
        raise ExportSettingsError(f"output: {settings.output!r} 不是 None 或字符串")


def update_export_settings(
    project: Project,
    *,
    size: Any = _NOT_PASSED,
    fps: Any = _NOT_PASSED,
    crf: Any = _NOT_PASSED,
    apply_deflicker: Any = _NOT_PASSED,
    engine: Any = _NOT_PASSED,
    output: Any = _NOT_PASSED,
) -> ExportSettings:
    """Change the keywords passed; on any invalid value raise and leave the project untouched."""
    passed = {
        name: value
        for name, value in (
            ("size", size),
            ("fps", fps),
            ("crf", crf),
            ("apply_deflicker", apply_deflicker),
            ("engine", engine),
            ("output", output),
        )
        if value is not _NOT_PASSED
    }
    if (
        passed.get("apply_deflicker") is True
        and not project.export.apply_deflicker
        and (project.workflow.status(6) is not Status.DONE or project.workflow.is_stale(6))
    ):
        raise ExportSettingsError("apply_deflicker: True 需要步骤 6 已完成且未过期")
    new = replace(project.export, **passed)
    validate_export_settings(new, project.workflow)
    project.export = new
    project.workflow.set_input(
        Change.EXPORT_SETTINGS,
        (new.size, new.fps, new.crf, new.apply_deflicker, new.engine, new.output),
    )
    return new
