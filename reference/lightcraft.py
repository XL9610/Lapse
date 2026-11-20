"""Render a sequence with LightCraft's CLI: keyframe settings -> per-frame JPEG -> MP4.

    python -m lapse.lightcraft FOLDER -o OUT.mp4 --work WORKDIR [options]

Keyframes are photos graded in the LightCraft library (read-only). Settings are
interpolated across frames, Lapse's exposure correction is added, each frame is
rendered by lightcraft-cli, and ffmpeg assembles the video.
"""

import argparse
import copy
import csv
import json
import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

DEFAULT_CLI = r"<LAPSE_LIGHTCRAFT_CLI>"
DEFAULT_LIBRARY = os.path.join(os.path.expanduser("~"), "Pictures", "LightCraft Library")


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


def _collect(op, paths, settings):
    """Walk one catalog op (recursing into batches); the last setDevelop per id wins."""
    if not isinstance(op, dict):
        return
    kind = op.get("op")
    if kind == "batch":
        for sub in op.get("ops", []):
            _collect(sub, paths, settings)
    elif kind == "addPhoto":
        photo = op.get("photo") or {}
        src = photo.get("source") or {}
        if "id" in photo and src.get("type") == "file" and src.get("path"):
            paths[photo["id"]] = src["path"]
    elif kind == "setDevelop" and "id" in op and isinstance(op.get("settings"), dict):
        settings[op["id"]] = op["settings"]


def read_keyframes(library_dir):
    """{normalized photo path: develop settings} for every photo with a setDevelop."""
    log = os.path.join(library_dir, "catalog.log")
    if not os.path.isfile(log):
        return {}
    paths, settings = {}, {}
    with open(log, encoding="utf-8-sig") as f:
        for line in f:
            try:
                entry = json.loads(line) if line.strip() else None
            except ValueError:
                continue  # torn line from a running GUI
            if isinstance(entry, dict):
                _collect(entry.get("op"), paths, settings)
    return {_norm(paths[i]): s for i, s in settings.items() if i in paths}


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _mix(a, b, t, path):
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: (_mix(a[k], b[k], t, f"{path}.{k}" if path else k) if k in a and k in b
                    else copy.deepcopy(a[k] if k in a else b[k]))
                for k in list(a) + [k for k in b if k not in a]}
    if _is_num(a) and _is_num(b) and a != b:
        if path == "wb.temp" and a > 0 and b > 0:
            return 1 / ((1 - t) / a + t / b)  # white balance is linear in 1/temp
        return a + (b - a) * t
    return copy.deepcopy(a)  # strings, bools, lists, None: the earlier key


def interpolate(keys, index):
    """Settings at `index` from [(frame_index, settings)] sorted by index."""
    if index <= keys[0][0]:
        return copy.deepcopy(keys[0][1])
    if index >= keys[-1][0]:
        return copy.deepcopy(keys[-1][1])
    for (i0, a), (i1, b) in zip(keys, keys[1:]):
        if i0 <= index <= i1:
            if index in (i0, i1):
                return copy.deepcopy(a if index == i0 else b)
            return _mix(a, b, (index - i0) / (i1 - i0), "")
    raise ValueError("keys must be sorted by frame index")


def with_level(settings, corr):
    """Copy of settings with light.exposure += corr, clamped to [-5, 5]."""
    out = copy.deepcopy(settings)
    if corr is not None and math.isfinite(corr):
        light = out.setdefault("light", {})
        light["exposure"] = min(5.0, max(-5.0, float(light.get("exposure", 0.0)) + corr))
    return out


def _run_cli(cli, args):
    r = subprocess.run([cli, *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(f"lightcraft-cli {args[0]} failed: {r.stderr.strip()}")
    return r.stdout


def _develop_get(cli, src=None):
    """develop.get of src's sidecar settings, or of LightCraft's demo factory defaults."""
    head = ["run", "--import", src] if src else ["run", "--demo", "develop.reset"]
    out = _run_cli(cli, [*head, "develop.get"])
    msg = json.loads([ln for ln in out.splitlines() if ln.strip().startswith("{")][-1])
    if not msg.get("ok"):
        raise RuntimeError(f"develop.get failed for {src}: {msg}")
    return msg["result"]


def _factory_defaults(cli):
    s = _develop_get(cli)
    if s["light"]["exposure"] != 0 or s["light"]["contrast"] != 0 or s["masks"] or s["wb"]["mode"] != "asShot":
        raise RuntimeError(f"factory defaults not as expected: light {s['light']}, "
                           f"masks {s['masks']}, wb mode {s['wb']['mode']}")
    return s


def _probe_ratios(cli, src, settings_path, work, sets=()):
    """(log2 B/R, G balance) of a 480 px render with optional --set overrides."""
    out = os.path.join(work, "_probe.jpg")
    args = ["render", src, "-o", out, "--size", "480"]
    if settings_path:
        args += ["--settings", settings_path]
    for kv in sets:
        args += ["--set", kv]
    _run_cli(cli, args)
    m = ((np.asarray(Image.open(out).convert("RGB"), float) / 255) ** 2.2).reshape(-1, 3).mean(0)
    return np.log2(m[2] / m[0]), np.log2(m[1] ** 2 / (m[0] * m[2]))


def _bisect(f, lo, hi, target, n):
    flo = f(lo) - target
    for _ in range(n):
        mid = (lo + hi) / 2
        fm = f(mid) - target
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


def resolve_white_balance(cli, src, settings, work):
    """Custom temp/tint that reproduce an as-shot keyframe's colour (from the spike's asshot.py)."""
    os.makedirs(work, exist_ok=True)
    sp = os.path.join(work, "_ref_settings.json")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(settings, f)
    ref = _probe_ratios(cli, src, sp, work)
    temp, tint = 6500.0, 0.0
    for _ in range(2):
        temp = float(np.exp(_bisect(
            lambda lt: _probe_ratios(cli, src, sp, work, [f"wb.temp={np.exp(lt)}", f"wb.tint={tint}"])[0],
            np.log(2500), np.log(20000), ref[0], 9)))
        tint = _bisect(
            lambda t: _probe_ratios(cli, src, sp, work, [f"wb.temp={temp}", f"wb.tint={t}"])[1],
            -100, 100, ref[1], 7)
    return {**settings["wb"], "mode": "custom", "temp": temp, "tint": tint}


def _render_job(cli, src, settings, settings_dir, frames_dir, pos, size, quality):
    """Render one frame unless its JPEG already matches. Returns True when it rendered."""
    sp = os.path.join(settings_dir, f"{pos:04d}.json")
    fp = os.path.join(frames_dir, f"{pos:04d}.jpg")
    if os.path.isfile(fp) and os.path.isfile(sp):
        with open(sp, encoding="utf-8") as f:
            if json.load(f) == settings:
                return False
    if os.path.exists(fp):
        os.remove(fp)  # never leave a stale JPEG that could look valid
    tmp = os.path.join(settings_dir, f"{pos:04d}.tmp.json")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(settings, f)
    _run_cli(cli, ["render", src, "-o", fp, "--settings", tmp,
                   "--size", str(size), "--quality", str(quality)])
    os.replace(tmp, sp)  # the settings file appears only after a successful render
    return True


def rendered_ev(image_array):
    """Log-average luminance (EV) of an 8-bit sRGB RGB array, like a rendered probe."""
    lin = (np.asarray(image_array, float) / 255) ** 2.2
    lum = lin @ np.array([0.2126, 0.7152, 0.0722])
    return float(np.mean(np.log2(np.maximum(lum, 1e-4))))


def visual_step(exposure, residual, slope):
    """Exposure that cancels a rendered-EV residual; slope is clamped to [0.5, 3]."""
    slope = min(3.0, max(0.5, slope))
    return min(5.0, max(-5.0, exposure - residual / slope))


def _probe_ev(path):
    with Image.open(path) as im:
        return rendered_ev(np.asarray(im.convert("RGB")))


def _probe(cli, frames, settings, visual_dir, positions, workers):
    """Render positions at 480 px (skipping up-to-date ones); EV per position, in order."""
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(lambda p: _render_job(cli, frames[p].path, settings[p], visual_dir,
                                          visual_dir, p, 480, 90), positions))
    return [_probe_ev(os.path.join(visual_dir, f"{p:04d}.jpg")) for p in positions]


def visual_deflicker(cli, frames, settings, visual_dir, workers, passes):
    """Nudge settings[p]['light']['exposure'] in place so rendered EV follows a smooth trend.

    Returns (last measured EV per frame, total exposure change per frame).
    """
    from .level import level

    n = len(frames)
    base = [s["light"]["exposure"] for s in settings]
    meas = np.array(_probe(cli, frames, settings, visual_dir, range(n), workers))
    probed = list(base)  # exposure at each frame's latest probe
    slope = np.ones(n)
    for p in range(1, passes + 1):
        residual = meas - level(meas, np.zeros(n))[1]
        worst = float(np.abs(residual).max())
        todo = np.flatnonzero(np.abs(residual) > 0.01)
        print(f"visual pass {p}: {len(todo)} frames adjusted, residual std "
              f"{residual.std():.4f} max {worst:.4f} EV", flush=True)
        if worst < 0.02:
            break
        for q in todo:
            light = settings[q]["light"]
            light["exposure"] = visual_step(light["exposure"], residual[q], slope[q])
        changed = [q for q in todo if settings[q]["light"]["exposure"] != probed[q]]
        for q in todo:
            if q not in changed:
                slope[q] = 1.0
        for q, ev in zip(changed, _probe(cli, frames, settings, visual_dir, changed, workers)):
            now = settings[q]["light"]["exposure"]
            slope[q] = (ev - meas[q]) / (now - probed[q])  # observed, clamped in visual_step
            meas[q], probed[q] = ev, now
    adjust = [settings[p]["light"]["exposure"] - base[p] for p in range(n)]
    return meas.tolist(), adjust


def keyframe_indexes(frames, library):
    """Frame indexes whose photo is a real keyframe in the library."""
    return {f.index for f in frames if _norm(f.path) in library}


def _measure_lum(frames, work, camera_wb, jobs):
    """Set frame.lum, caching results in work/lum.json by file name, size and mtime."""
    from .measure import measure_frame

    cache_path = os.path.join(work, "lum.json")
    cache = {}
    if os.path.isfile(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)

    def key(fr):
        st = os.stat(fr.path)
        return f"{os.path.basename(fr.path)}|{st.st_size}|{st.st_mtime_ns}"

    keys = {fr.index: key(fr) for fr in frames}
    todo = [fr for fr in frames if keys[fr.index] not in cache]
    if todo:
        with ThreadPoolExecutor(jobs) as ex:
            values = list(ex.map(lambda fr: measure_frame(fr.path, camera_wb=camera_wb), todo))
        cache.update({keys[fr.index]: v for fr, v in zip(todo, values)})
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    for fr in frames:
        fr.lum = float(cache[keys[fr.index]])


def _keyframe_settings(cli, frames, library, work, base):
    """Keyframes as [(frame_index, settings)]; without keyframes, the base settings."""
    key_frames = [f for f in frames if _norm(f.path) in library]
    if not key_frames:
        if base == "sidecar":
            print(f"no keyframes in the library; base = sidecar of {os.path.basename(frames[0].path)}")
            return [(frames[0].index, _develop_get(cli, frames[0].path))]
        print("no keyframes in the library; base = LightCraft factory defaults")
        return [(frames[0].index, _factory_defaults(cli))]
    print("keyframes: " + ", ".join(f"{f.index} ({os.path.basename(f.path)})" for f in key_frames))
    keys = [(f.index, library[_norm(f.path)]) for f in key_frames]
    if len(keys) >= 2 and any(s["wb"].get("mode") != "custom" for _, s in keys):
        for n, (idx, s) in enumerate(keys):
            if s["wb"].get("mode") == "custom":
                continue
            cached = os.path.join(work, "probe", f"wb-{idx:04d}.json")
            if os.path.isfile(cached):
                with open(cached, encoding="utf-8") as f:
                    s = {**s, "wb": json.load(f)}
            else:
                src = next(f.path for f in frames if f.index == idx)
                s = {**s, "wb": resolve_white_balance(cli, src, s, os.path.join(work, "probe"))}
                with open(cached, "w", encoding="utf-8") as f:
                    json.dump(s["wb"], f)
            print(f"frame {idx}: as-shot white balance -> temp {s['wb']['temp']:.0f} "
                  f"tint {s['wb']['tint']:.1f}")
            keys[n] = (idx, s)
    return keys


def main(argv=None):
    from .importer import import_sequence
    from .pipeline import apply_level, selected_frames

    ap = argparse.ArgumentParser(prog="python -m lapse.lightcraft")
    ap.add_argument("folder")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--in-frame", type=int)
    ap.add_argument("--out-frame", type=int)
    ap.add_argument("--fps", type=int, default=25)
    ap.add_argument("--size", type=int, default=1920)
    ap.add_argument("--quality", type=int, default=95)
    ap.add_argument("--no-level", action="store_true")
    ap.add_argument("--library", default=DEFAULT_LIBRARY)
    ap.add_argument("--cli", default=DEFAULT_CLI)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--base", choices=["default", "sidecar"], default="default",
                    help="settings when no keyframe is selected: factory defaults or first frame's sidecar")
    ap.add_argument("--visual-passes", type=int, default=2,
                    help="rendered-brightness correction passes at 480 px (0 disables)")
    a = ap.parse_args(argv)

    seq = import_sequence(a.folder)
    if a.in_frame is not None:
        seq.trim_in = a.in_frame
    if a.out_frame is not None:
        seq.trim_out = a.out_frame
    frames = selected_frames(seq)
    if not frames:
        raise SystemExit("no frames in the trim range")

    work = os.path.abspath(a.work)
    settings_dir, frames_dir = os.path.join(work, "settings"), os.path.join(work, "frames")
    os.makedirs(settings_dir, exist_ok=True)
    os.makedirs(frames_dir, exist_ok=True)

    library = read_keyframes(a.library)
    keys = _keyframe_settings(a.cli, frames, library, work, a.base)

    if not a.no_level:  # with --no-level every corr stays NaN and adds nothing
        _measure_lum(frames, work, seq.camera_wb, a.jobs)
        lum = [float("nan")] * len(seq.frames)  # apply_level wants one value per sequence frame
        for f in frames:
            lum[f.index] = f.lum
        apply_level(seq, lum)

    settings = [with_level(interpolate(keys, fr.index), fr.corr) for fr in frames]
    visual_ev, visual_adjust = [None] * len(frames), [0.0] * len(frames)
    if a.visual_passes > 0:
        visual_dir = os.path.join(work, "visual")
        os.makedirs(visual_dir, exist_ok=True)
        visual_ev, visual_adjust = visual_deflicker(a.cli, frames, settings, visual_dir,
                                                    a.jobs, a.visual_passes)
    jobs = [(pos, fr, s) for pos, (fr, s) in enumerate(zip(frames, settings))]
    rendered = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        futs = [ex.submit(_render_job, a.cli, fr.path, s, settings_dir, frames_dir,
                          pos, a.size, a.quality) for pos, fr, s in jobs]
        try:
            for n, fut in enumerate(futs, 1):
                rendered += bool(fut.result())
                if n % 20 == 0 or n == len(futs):
                    print(f"rendered {n}/{len(futs)}")
        except Exception:
            for fut in futs:
                fut.cancel()
            raise
    print(f"frames: {rendered} rendered, {len(futs) - rendered} skipped")

    out = os.path.abspath(a.output)
    subprocess.run(["ffmpeg", "-y", "-framerate", str(a.fps),
                    "-i", os.path.join(frames_dir, "%04d.jpg"), "-frames:v", str(len(jobs)),
                    "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", out], check=True)

    key_idx = keyframe_indexes(frames, library)
    with open(os.path.join(work, "frames.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["position", "file", "lum", "corr", "exposure", "wb_temp", "wb_tint", "is_keyframe",
                    "visual_ev", "visual_adjust"])
        for pos, fr, s in jobs:
            w.writerow([pos, os.path.basename(fr.path), fr.lum, fr.corr, s["light"]["exposure"],
                        s["wb"].get("temp"), s["wb"].get("tint"), fr.index in key_idx,
                        visual_ev[pos], visual_adjust[pos]])
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
