"""RawpyBackend — standalone RAW renderer (E04, milestones A/B/C).

Pipeline (ARCHITECTURE.md §8); which stage does what is explicit:

  rawpy.postprocess (LibRaw, FIXED params)  — black level, white-level
      reference scaling, camera WB, demosaic (AHD pinned), camera->sRGB
      matrix. Output: uint16 LINEAR-light sRGB — no transfer function, no
      auto brightening, no highlight reconstruction, no exposure.
  /65535                                     — float32 linear RGB in [0,1]
  apply_recipe (Lapse, pure)                 — exposure (linear EV multiply);
      manual WB gains ON TOP of camera WB (defined daylight-locus semantics,
      NOT Lightroom-equivalent); basic contrast/highlights/shadows curves.
  encode (Lapse, pure)                       — sRGB transfer + JPEG (8-bit)
      or TIFF (16-bit + sRGB ICC).

Lapse never applies exposure or a transfer function twice. Highlight handling
is Clip: channels are clipped to a common white point so a clipped highlight
cannot gain-clip R/B independently (which would fringe it magenta). No
highlight RECOVERY (reconstruction) is claimed, and automatic maximum
adjustment is disabled (adjust_maximum_thr=0.0) to keep the decode scale fixed
per frame rather than content-dependent.
"""

import os

import numpy as np
import rawpy
from PIL import Image

from .analysis import linear_to_srgb, srgb_icc_bytes, srgb_to_linear
from .render import classify_recipe

DEMOSAIC = rawpy.DemosaicAlgorithm.AHD

# Camera WB metadata missing -> FIXED unity multipliers. LibRaw's silent
# per-frame grey-box AUTO fallback must never fire in a timelapse (WB flicker
# by design) — the guard below always supplies an explicit user_wb instead.
FALLBACK_USER_WB = (1.0, 1.0, 1.0, 1.0)


def _fixed_params(has_camera_wb, half_size=False, user_wb=None):
    p = rawpy.Params(
        demosaic_algorithm=DEMOSAIC,
        half_size=half_size,
        four_color_rgb=False,
        fbdd_noise_reduction=rawpy.FBDDNoiseReductionMode.Off,
        output_color=rawpy.ColorSpace.sRGB,
        output_bps=16,
        no_auto_bright=True,       # per-frame histogram stretch = flicker
        bright=1.0,                # any other value is exposure inside rawpy
        no_auto_scale=False,       # True would skip WB AND white scaling entirely
        gamma=(1.0, 1.0),          # true linear (rawpy inverts power -> LibRaw 1,1)
        highlight_mode=rawpy.HighlightMode.Clip,
        # Clip clamps all channels to a common white point so a clipped
        # highlight cannot gain-clip R/B independently (Ignore left a magenta
        # fringe on the moon/tower highlights). No highlight RECONSTRUCTION.
        exp_shift=None,            # no exposure inside LibRaw (we do it in linear)
        exp_preserve_highlights=0.0,
        adjust_maximum_thr=0.0,    # DISABLE automatic maximum adjustment: the
        # decode scale stays fixed per frame (no content-dependent rescaling).
        use_camera_wb=bool(has_camera_wb and user_wb is None),
        # rawpy accepts user_wb in the constructor and stores it as LibRaw's
        # user_mul. Assigning p.user_wb after construction only creates a
        # Python attribute and LibRaw silently ignores it.
        user_wb=(list(user_wb) if user_wb is not None else
                 (list(FALLBACK_USER_WB) if not has_camera_wb else None)),
    )
    return p


def _normalized_camera_wb(multipliers):
    try:
        values = tuple(float(v) for v in multipliers)
    except (TypeError, ValueError):
        return None
    if (len(values) != 4 or not np.all(np.isfinite(values))
            or values[1] <= 0 or values[0] <= 0):
        return None
    return tuple(v / values[1] for v in values)


def camera_wb_for_frames(frames):
    """Read one sequence-locked WB from its first usable RAW frame.

    The result is normalized to the green multiplier, as expected by
    rawpy.Params(user_wb=...). Missing or unreadable RAW metadata returns None.
    """
    for frame in frames:
        path = getattr(frame, "path", frame)
        if not isinstance(path, str) or not path:
            continue
        if os.path.splitext(path)[1].lower() not in (
                ".arw", ".cr2", ".cr3", ".nef", ".dng", ".raf",
                ".orf", ".rw2"):
            continue
        try:
            with rawpy.imread(path) as raw:
                wb = _normalized_camera_wb(raw.camera_whitebalance)
            if wb is not None:
                return wb
        except (rawpy.LibRawError, OSError):
            continue
    return None


def decode_linear(raw, half_size=False, camera_wb=None):
    """rawpy fixed-param decode -> float32 linear-light sRGB in [0,1].

    Camera WB is used when the file carries WB metadata (LibRaw's own
    availability test cam_mul[0] > 0.00001); otherwise a FIXED unity user_wb
    replaces it — never LibRaw's per-frame grey-box auto WB.
    """
    cam = raw.camera_whitebalance
    locked_wb = (_normalized_camera_wb(camera_wb)
                 if camera_wb is not None else None)
    has_camera_wb = cam[0] > 0.00001
    sizes = raw.sizes
    left = int(sizes.crop_left_margin)
    top = int(sizes.crop_top_margin)
    width = int(sizes.crop_width)
    height = int(sizes.crop_height)
    raw_width = int(sizes.width)
    raw_height = int(sizes.height)
    flip = int(sizes.flip)
    rgb16 = raw.postprocess(_fixed_params(
        has_camera_wb, half_size=half_size,
        user_wb=locked_wb if locked_wb is not None else None))

    # LibRaw's postprocess includes the optical-black margins on some cameras.
    # crop_* describes the active rectangle before LibRaw applies sizes.flip;
    # transform that rectangle into the returned image's orientation first.
    if flip == 3:  # 180 degrees
        left, top = raw_width - left - width, raw_height - top - height
    elif flip == 5:  # 90 degrees counter-clockwise
        left, top, width, height = (
            top, raw_width - left - width, height, width)
    elif flip == 6:  # 90 degrees clockwise
        left, top, width, height = (
            raw_height - top - height, left, height, width)
    elif flip == 2:  # horizontal mirror
        left = raw_width - left - width
    elif flip == 4:  # vertical mirror
        top = raw_height - top - height
    scale = 2 if half_size else 1
    left //= scale
    top //= scale
    width //= scale
    height //= scale
    if width > 0 and height > 0:
        right = min(rgb16.shape[1], left + width)
        bottom = min(rgb16.shape[0], top + height)
        rgb16 = rgb16[top:bottom, left:right]
    return rgb16.astype(np.float32) / 65535.0


def wb_gains(temperature, tint):
    """Manual WB gains in LINEAR sRGB space, applied ON TOP of camera WB.

    Defined semantics (documented; deliberately NOT claimed equivalent to
    Lightroom temperature/tint):
    - temperature K -> white point on the Planckian locus below 4000 K and
      daylight locus from 4000-25000 K.
    - tint (registry units) shifts y by tint * 1e-4 (magenta-green axis);
      positive tint -> magenta direction.
    - gains = D65_XYZ / white_XYZ, normalised so G = 1.
    - temperature=6500, tint=0 -> gains ~= (1,1,1): identity on top of the
      camera WB, so the as-shot look is the neutral point of the control.
    """
    t = min(25000.0, max(2000.0, float(temperature)))
    if t < 4000.0:
        if t <= 2222.0:
            xd = (-0.2661239e9 / t ** 3 - 0.2343580e6 / t ** 2
                  + 0.8776956e3 / t + 0.179910)
            yd = (-1.1063814 * xd ** 3 - 1.34811020 * xd ** 2
                  + 2.18555832 * xd - 0.20219683)
        else:
            xd = (-0.2661239e9 / t ** 3 - 0.2343580e6 / t ** 2
                  + 0.8776956e3 / t + 0.179910)
            yd = (-0.9549476 * xd ** 3 - 1.37418593 * xd ** 2
                  + 2.09137015 * xd - 0.16748867)
    elif t <= 7000.0:
        xd = (-4.6070e9 / t ** 3 + 2.9678e6 / t ** 2
              + 0.09911e3 / t + 0.244063)
        yd = -3.000 * xd ** 2 + 2.870 * xd - 0.275
    else:
        xd = (-2.0064e9 / t ** 3 + 1.9018e6 / t ** 2
              + 0.24748e3 / t + 0.237040)
        yd = -3.000 * xd ** 2 + 2.870 * xd - 0.275
    yd += float(tint) * 1e-4
    xyz = np.array([xd / yd, 1.0, (1.0 - xd - yd) / yd])
    d65 = np.array([0.95047, 1.0, 1.08883])
    gains = d65 / xyz
    return tuple(gains / gains[1])


def apply_recipe(lin, recipe, base_tone=True):
    """Lapse's own ops on float32 linear RGB in [0,1] (pure; new array).

    Exposure and WB stay scene-linear. A fixed luminance S-curve supplies the
    base rendering, then contrast pivots around 18% gray and shadow/highlight
    moves use separate luminance masks. RGB is scaled by the luminance change
    so adjustments preserve hue. The input is never modified.
    """
    out = np.array(lin, dtype=np.float32, copy=True)
    out *= np.float32(2.0 ** float(recipe.get("exposure", 0.0)))
    temperature = recipe.get("temperature", 6500.0)
    tint = recipe.get("tint", 0.0)
    if temperature != 6500.0 or tint != 0.0:
        gains = np.asarray(wb_gains(temperature, tint), dtype=np.float32)
        out *= gains / gains.min()
        np.clip(out, 0.0, 1.0, out=out)

    weights = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    rgb_image = out.ndim >= 3 and out.shape[-1] == 3

    def luminance():
        return (np.sum(out * weights, axis=-1) if rgb_image else out)

    y = luminance()

    if base_tone:
        # Fixed ACES-fit base curve with a constant 0.6 EV input placement. It
        # brings linear RAW into a display-ready range and rolls off highlights
        # without content-dependent exposure or per-frame stretching.
        x = np.maximum(y, 0.0) * np.float32(2.0 ** 0.6)
        mapped = (x * (2.51 * x + 0.03)
                  / (x * (2.43 * x + 0.59) + 0.14))
        # Join the curve smoothly to display white, leaving the existing
        # rendering below the brightest highlights untouched.
        white_x = np.float32(2.0 ** 0.6)
        white_level = (white_x * (2.51 * white_x + 0.03)
                       / (white_x * (2.43 * white_x + 0.59) + 0.14))
        t = np.clip((y - 0.7) / 0.3, 0.0, 1.0)
        mapped += (1.0 - white_level) * t * t * (3.0 - 2.0 * t)
        scale = np.divide(mapped, np.maximum(y, 1e-8),
                          out=np.zeros_like(mapped), where=y > 0)
        if rgb_image:
            out *= scale[..., None]
        else:
            out[...] = mapped

        if rgb_image:
            y = luminance()
            gray = y[..., None]
            out = gray + np.float32(1.15) * (out - gray)

    def remap_luminance(target):
        nonlocal out
        current = luminance()
        if rgb_image:
            factor = np.divide(target, np.maximum(current, 1e-8),
                               out=np.ones_like(current), where=current > 0)
            out *= factor[..., None]
        else:
            out[...] = target

    contrast = float(recipe.get("contrast", 0.0))
    if contrast:
        y = np.maximum(luminance(), 1e-8)
        factor = 1.0 + contrast / 200.0
        target = 0.18 * np.power(y / 0.18, factor)
        remap_luminance(target)

    shadows = float(recipe.get("shadows", 0.0))
    if shadows:
        y = luminance()
        t = np.clip((y - 0.04) / (0.40 - 0.04), 0.0, 1.0)
        shadow_mask = 1.0 - t * t * (3.0 - 2.0 * t)
        target = y * np.exp2((shadows / 100.0) * 1.2 * shadow_mask)
        remap_luminance(target)

    highlights = float(recipe.get("highlights", 0.0))
    if highlights:
        y = luminance()
        t = np.clip((y - 0.30) / (0.90 - 0.30), 0.0, 1.0)
        highlight_mask = t * t * (3.0 - 2.0 * t)
        target = y * np.exp2((highlights / 100.0) * 1.0 * highlight_mask)
        remap_luminance(target)

    np.clip(out, 0.0, 1.0, out=out)
    return out


class RawpyBackend:
    """RAW -> edited image renderer; JPEG (8-bit) or TIFF (16-bit + ICC),
    selected by the destination suffix."""

    SUPPORTED = ("exposure", "temperature", "tint",
                 "contrast", "highlights", "shadows")

    def render(self, src, dst, recipe, quality=95):
        if os.path.abspath(src) == os.path.abspath(dst):
            raise ValueError("refusing to overwrite the source file")
        ext = os.path.splitext(dst)[1].lower()
        if ext not in (".jpg", ".jpeg", ".tif", ".tiff"):
            raise ValueError(
                f"unsupported destination suffix {dst!r} "
                "(expected .jpg/.jpeg/.tif/.tiff)")
        result = classify_recipe(recipe, supported=self.SUPPORTED)
        from .importer import RAW_EXTS
        is_raw = os.path.splitext(src)[1].lower() in RAW_EXTS
        try:
            if is_raw:
                with rawpy.imread(src) as raw:
                    lin = decode_linear(raw, camera_wb=recipe.get("_camera_wb"))
            else:
                with Image.open(src) as image:
                    lin = srgb_to_linear(np.asarray(image.convert("RGB")))
        except (rawpy.LibRawError, OSError) as e:
            raise ValueError(f"cannot decode image file {src}: {e}") from e
        out = apply_recipe(lin, recipe, base_tone=is_raw)
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        tmp = dst + ".tmp"
        if ext in (".tif", ".tiff"):
            _write_tiff(out, tmp)
        else:
            _write_jpeg(out, tmp, quality)
        os.replace(tmp, dst)  # atomic: no truncated frames, ever
        return result


def _write_jpeg(lin, path, quality=95):
    rgb8 = (linear_to_srgb(lin) * 255.0 + 0.5).astype(np.uint8)
    Image.fromarray(rgb8, "RGB").save(path, format="JPEG", quality=quality,
                                      icc_profile=srgb_icc_bytes())


def _write_tiff(lin, path):
    import tifffile
    rgb16 = (linear_to_srgb(lin) * 65535.0 + 0.5).astype(np.uint16)
    tifffile.imwrite(path, rgb16, photometric="rgb",
                     iccprofile=srgb_icc_bytes())


def demo() -> None:
    """Runnable check: decode one real ARW, render +/-1 EV, measure the EVs."""
    import glob
    import tempfile
    from .analysis import luminance_ev
    arws = sorted(glob.glob(r"<FOOTAGE>\*.ARW"))
    assert arws, "no ARW files to demo against"
    td = tempfile.mkdtemp(prefix="lapse_raw_demo_")
    backend = RawpyBackend()
    evs = {}
    for ev in (0.0, -1.0, 1.0):
        dst = os.path.join(td, f"ev{ev}.jpg")
        backend.render(arws[0], dst, {"exposure": ev})
        with Image.open(dst) as img:
            evs[ev] = luminance_ev(np.asarray(img.convert("RGB")))
    print(f"raw render OK: {os.path.basename(arws[0])} "
          f"EV(0)={evs[0.0]:.3f} EV(-1)={evs[-1.0]:.3f} (+{evs[-1.0]-evs[0.0]:.3f}) "
          f"EV(+1)={evs[1.0]:.3f} (+{evs[1.0]-evs[0.0]:.3f})")


if __name__ == "__main__":
    demo()
