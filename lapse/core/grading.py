"""What a LightCraft read-back changed (LC-AC6, LC-AC13): plain data, no Qt, no I/O.

`diff_params` compares two `develop.get` results, `param_label` names a changed parameter in
Chinese (UI-R7: never the dotted path) and `grade_summary` is the one sentence shown by the
command line and the window.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

LABELS = {
    "light.exposure": "曝光",
    "light.contrast": "对比度",
    "light.highlights": "高光",
    "light.shadows": "阴影",
    "light.whites": "白色色阶",
    "light.blacks": "黑色色阶",
    "wb.temp": "色温",
    "wb.tint": "色调",
    "wb.mode": "白平衡",
    "color.saturation": "饱和度",
    "color.vibrance": "自然饱和度",
    "effects.clarity": "清晰度",
    "effects.texture": "纹理",
    "effects.dehaze": "去朦胧",
    "masks": "蒙版",
}

GROUPS = {
    "light": "光线",
    "wb": "白平衡",
    "color": "颜色",
    "effects": "效果",
    "curve": "曲线",
    "mixer": "混色",
    "bw_mix": "黑白混色",
    "calibration": "校准",
    "grading": "色彩分级",
    "detail": "细节",
    "optics": "镜头校正",
    "geometry": "几何",
    "crop": "裁剪",
    "vignette": "暗角",
    "grain": "颗粒",
    "lens_blur": "镜头模糊",
    "enhance": "增强",
    "profile": "配置文件",
    "point_colors": "点颜色",
    "red_eye": "红眼",
    "spots": "污点",
    "masks": "蒙版",
    "treatment": "处理方式",
    "process": "处理版本",
    "version": "处理版本",
    "orientation": "方向",
    "disabled_sections": "停用的分区",
}

OTHER = "其他参数"


def diff_params(old: dict[str, Any], new: dict[str, Any], prefix: str = "") -> list[str]:
    """The sorted dotted paths of the leaves that differ; a list or other non-dict is one leaf."""
    paths = []
    for key in sorted(old.keys() | new.keys()):
        path = f"{prefix}{key}"
        if key not in old or key not in new:
            paths.append(path)
        elif isinstance(old[key], dict) and isinstance(new[key], dict):
            paths.extend(diff_params(old[key], new[key], f"{path}."))
        elif old[key] != new[key]:
            paths.append(path)
    return paths


def param_label(path: str) -> str:
    """The Chinese display name of a parameter path."""
    return LABELS.get(path) or GROUPS.get(path.split(".")[0], OTHER)


@dataclass(frozen=True)
class GradeChange:
    keyframe: str
    params: tuple[str, ...]


def grade_summary(changes: list[GradeChange], *, frames: int = 2, labels: int = 3) -> str:
    """One sentence: the first ``frames`` key frames with at most ``labels`` names each."""
    if not changes:
        return "没有变化"
    parts = []
    for change in changes[:frames]:
        names = list(dict.fromkeys(param_label(p) for p in sorted(change.params)))
        text = f"{Path(change.keyframe).stem}的{'、'.join(names[:labels])}"
        if len(names) > labels:
            text += f"等 {len(names) - labels} 项"
        parts.append(text)
    if len(changes) > frames:
        parts.append(f"共 {len(changes)} 个关键帧有改动")
    return "，".join(parts)
