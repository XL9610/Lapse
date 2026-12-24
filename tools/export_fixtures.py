"""Export the reference fixtures in tests/fixtures/ (spec 92 §4, LC-R9).

Windows only, run once by the owner. The numbers come from the REA prototype
code, not from this package, so tests compare new code against an independent
answer. Run it with REA's own environment:

    <REA>/timelapse-editor/.venv/Scripts/python -I tools/export_fixtures.py \
        --rea <REA>/timelapse-editor frames bands lightcraft \
        --render fuji_sunset=<dir> --render skytree_sunrise=<dir> \
        --render skytree_sunrise_deflickered=<dir>

Footage folders and LightCraft paths come from .env.local (spec 92 §1).
Local paths are replaced by placeholders before anything is written.
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests", "fixtures")
SETS = {
    "fuji_sunset": "LAPSE_FOOTAGE_FUJI_SUNSET",
    "skytree_sunrise": "LAPSE_FOOTAGE_SKYTREE_SUNRISE",
    "fuji_moonset": "LAPSE_FOOTAGE_FUJI_MOONSET",
}


def load_env():
    path = os.path.join(ROOT, ".env.local")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    os.environ.setdefault(key.strip(), value.strip())


def placeholders():
    subs = {os.environ[v]: f"<{v}>" for v in SETS.values() if os.environ.get(v)}
    subs[os.path.expanduser("~")] = "<HOME>"
    return subs


def scrub(text, subs):
    for path, tag in sorted(subs.items(), key=lambda kv: -len(kv[0])):
        for form in {path, path.replace("\\", "/"), json.dumps(path)[1:-1]}:
            text = re.sub(re.escape(form), tag.replace("\\", "\\\\"), text, flags=re.I)
    return text


# ---------------------------------------------------------------- frames.csv
def frames(rea):
    import exifread
    from lapse.importer import RAW_EXTS, read_exif, shutter_seconds
    from lapse.measure import measure_frame

    def extra(path):
        with open(path, "rb") as f:
            t = exifread.process_file(f, details=False)
        g = lambda k: str(t.get(k, "")).strip()  # noqa: E731
        return g("EXIF SubSecTimeOriginal"), g("EXIF ExposureProgram"), g("Image Model")

    for name, var in SETS.items():
        folder = os.environ[var]
        paths = [
            os.path.join(folder, n)
            for n in os.listdir(folder)
            if os.path.splitext(n)[1].lower() in RAW_EXTS
        ]
        with ThreadPoolExecutor(8) as ex:
            meta = list(ex.map(read_exif, paths))
            more = list(ex.map(extra, paths))
        rows = []
        for p, m, (sub, program, model) in zip(paths, meta, more, strict=True):
            cap = m["extra"].get("capture", "")
            rows.append(
                [
                    os.path.basename(p),
                    f"{cap}.{sub}" if cap and sub else cap,
                    shutter_seconds(m["shutter"]),
                    m["aperture"],
                    m["iso"],
                    program,
                    model,
                ]
            )
        rows.sort(key=lambda r: (r[1], r[0]))  # SEQ-R1: capture time, then file name
        with ThreadPoolExecutor(4) as ex:
            lum = list(ex.map(measure_frame, [os.path.join(folder, r[0]) for r in rows]))
        os.makedirs(os.path.join(OUT, "footage", name), exist_ok=True)
        with open(
            os.path.join(OUT, "footage", name, "frames.csv"), "w", newline="", encoding="utf-8"
        ) as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "index",
                    "file",
                    "capture_time",
                    "shutter_s",
                    "aperture",
                    "iso",
                    "program",
                    "model",
                    "lum_ev",
                ]
            )
            for i, (r, v) in enumerate(zip(rows, lum, strict=True)):
                w.writerow([i, *r[:2], f"{r[2]:.8g}", r[3], r[4], r[5], r[6], f"{v:.6f}"])
        print(f"{name}: {len(rows)} frames")


# ---------------------------------------------------------- render_bands.csv
def band_scores(folder, radius=7, side=480, min_share=0.02):
    """VIS-R3 on a folder of rendered JPEGs; returns (residuals[N, 7], score[N])."""
    names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".jpg"))
    weights = np.array([0.2126, 0.7152, 0.0722], np.float32)

    def load(n):
        im = Image.open(os.path.join(folder, n)).convert("RGB")
        im.thumbnail((side, side))
        return np.asarray(im, np.float32) @ weights

    y = np.stack([load(n) for n in names])
    n = len(y)
    res = np.full((n, 7), np.nan)
    for i in range(n):
        lo = min(max(0, i - radius), max(0, n - 2 * radius - 1))
        ref = np.median(y[lo : lo + 2 * radius + 1], axis=0)
        band = np.minimum((ref // 32).astype(int), 7)
        for b in range(1, 8):
            m = band == b
            if m.mean() >= min_share:
                res[i, b - 1] = abs(np.log2(y[i][m].mean() + 1) - np.log2(ref[m].mean() + 1))
    return res, np.nanmax(np.where(np.isnan(res), -1, res), axis=1).clip(0)


def bands(renders):
    target = {
        "fuji_sunset": ("fuji_sunset", "render_bands.csv"),
        "skytree_sunrise": ("skytree_sunrise", "render_bands.csv"),
        "skytree_sunrise_deflickered": ("skytree_sunrise", "render_bands_deflickered.csv"),
    }
    for key, folder in renders.items():
        sub, fname = target[key]
        res, score = band_scores(folder)
        os.makedirs(os.path.join(OUT, "footage", sub), exist_ok=True)
        with open(os.path.join(OUT, "footage", sub, fname), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["index", *[f"band{b}" for b in range(1, 8)], "score"])
            for i, (r, s) in enumerate(zip(res, score, strict=True)):
                w.writerow([i, *["" if np.isnan(v) else f"{v:.5f}" for v in r], f"{s:.5f}"])
        print(f"{key}: {len(score)} frames, max score {score.max():.4f} at {int(score.argmax())}")


# ------------------------------------------------------------- lightcraft/*.json
def lightcraft():
    cli = os.environ["LAPSE_LIGHTCRAFT_CLI"]
    folder = os.environ["LAPSE_FOOTAGE_FUJI_SUNSET"]
    asshot, custom = (os.path.join(folder, f) for f in ("DSC00180.ARW", "DSC00163.ARW"))
    subs = placeholders()
    out = os.path.join(OUT, "lightcraft")
    os.makedirs(out, exist_ok=True)

    def run(*args):
        r = subprocess.run([cli, *args], capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            raise RuntimeError(f"{args}: {r.stderr.strip()}")
        return r.stdout

    def lines(text):
        return [json.loads(ln) for ln in text.splitlines() if ln.strip().startswith("{")]

    def save(name, obj):
        text = scrub(json.dumps(obj, indent=1, ensure_ascii=False), subs)
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            f.write(text + "\n")

    save("version.json", {"stdout": run("--version").strip()})
    save("develop_controls.json", lines(run("run", "--demo", "develop.controls"))[0])

    def lens_status(env):
        r = subprocess.run(
            [cli, "run", "--demo", "lens.databaseStatus"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        if r.returncode:
            raise RuntimeError(f"lens.databaseStatus: {r.stderr.strip()}")
        rec = lines(r.stdout)[0]
        if rec["result"].get("dir") is not None:  # a local path: never recorded (LC-R16)
            rec["result"]["dir"] = "<LENSFUN_DIR>"
        return rec

    save("lens_database_status.json", lens_status(None))
    with tempfile.TemporaryDirectory() as empty:
        save(
            "lens_database_status_empty.json",
            lens_status({**os.environ, "LIGHTCRAFT_LENSFUN_DIR": empty}),
        )
    save("factory_defaults.json", lines(run("run", "--demo", "develop.reset", "develop.get"))[-1])
    with tempfile.TemporaryDirectory() as lib:
        subs[lib] = "<LIBRARY>"
        imported, query = lines(
            run(
                "run",
                "--library",
                lib,
                "library.import",
                json.dumps({"paths": [asshot, custom], "mode": "add"}),
                "catalog.query",  # this recorder runs on the REA prototype, not on `lapse`
                json.dumps({"filter": {}, "limit": 1_000_000}),  # every photo, the whole view
            )
        )
        save("library_import.json", imported)
        save("catalog_query.json", query)
        ids = {p["fileName"]: p["id"] for p in query["result"]["photos"]}
        save(
            "develop_get_asshot.json",
            lines(
                run("run", "--library", lib, "develop.get", json.dumps({"id": ids["DSC00180.ARW"]}))
            )[0],
        )
        cid = ids["DSC00163.ARW"]
        rec = lines(
            run(
                "run",
                "--library",
                lib,
                "library.select",
                json.dumps({"ids": [cid], "active": cid}),
                "develop.set",
                "control=wb.temp",
                "value=4800",
                "develop.set",
                "control=light.exposure",
                "value=-0.4",
                "develop.get",
                json.dumps({"id": cid}),
            )
        )
        save("develop_get_custom.json", rec[-1])


def camera_defaults():
    """TR-R3 base: first frame of each set imported, reset (drops any XMP, LC-R11), develop.get."""
    cli = os.environ["LAPSE_LIGHTCRAFT_CLI"]
    subs = placeholders()
    for key in ("fuji_sunset", "skytree_sunrise"):
        with open(os.path.join(OUT, "footage", key, "frames.csv"), encoding="utf-8") as f:
            first = next(csv.DictReader(f))["file"]
        src = os.path.join(os.environ[SETS[key]], first)
        with tempfile.TemporaryDirectory() as lib:
            subs[lib] = "<LIBRARY>"

            def run(*args, lib=lib):
                r = subprocess.run(
                    [cli, "run", "--library", lib, *args],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                if r.returncode:
                    raise RuntimeError(f"{args}: {r.stderr.strip()}")
                return [json.loads(ln) for ln in r.stdout.splitlines() if ln.startswith("{")]

            imported = run("library.import", json.dumps({"paths": [src], "mode": "add"}))[0]
            (pid,) = imported["result"]["imported"]
            got = run(
                "develop.reset", json.dumps({"ids": [pid]}), "develop.get", json.dumps({"id": pid})
            )
            rec = {"source": first, **got[-1]}
        text = scrub(json.dumps(rec, indent=1, ensure_ascii=False), subs)
        with open(
            os.path.join(OUT, "lightcraft", f"camera_defaults_{key}.json"), "w", encoding="utf-8"
        ) as f:
            f.write(text + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rea", required=True, help="REA timelapse-editor directory")
    ap.add_argument("--render", action="append", default=[], metavar="KEY=DIR")
    ap.add_argument("parts", nargs="+", choices=["frames", "bands", "lightcraft", "camera"])
    a = ap.parse_args()
    load_env()
    sys.path.insert(0, a.rea)
    if "frames" in a.parts:
        frames(a.rea)
    if "bands" in a.parts:
        bands(dict(kv.split("=", 1) for kv in a.render))
    if "lightcraft" in a.parts:
        lightcraft()
    if "camera" in a.parts:
        camera_defaults()


if __name__ == "__main__":
    main()
