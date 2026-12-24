"""A stand-in for the render libraries of `lightcraft-cli` (spec 12 LC-R18 to LC-R20): the commands
`run --library <render library> ...` and `run --library <library> --script <file>` as the real
program answers them (spec 12 §1.3): one JSON line per script command, written as each command
ends, and for `app.export` the file exists when its line is out.

`Libraries.answer` returns None for anything that is not a render library, so a stand-in CLI puts
it first in its own `__call__`. The frames it exported are kept in `exports` and, in the shape the
old `render` calls had, in `legacy` (`calls_of("render")` of the older tests)."""

import json
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from lapse import guard

LIBRARY_PREFIX = "render-library-"


def is_render_library(args) -> bool:
    return (
        len(args) > 4
        and args[1] == "run"
        and args[2] == "--library"
        and Path(str(args[3])).name.startswith(LIBRARY_PREFIX)
    )


def profile_command(profiles: dict, name: str, params: dict) -> Any:
    """`profile.import` and `profiles.camera` of a library whose profiles are ``profiles`` (file
    name -> entry): the file is renamed on import (`lapse-<hash>.dcp` becomes
    `Profiles\\lapse-lapse-<hash>.dcp`, id `dcp:lapse-lapse-<hash>`), the name is the file's
    `ProfileName`, and the same file again gives the same id with `existing` (spec 12 §1.3, as
    recorded in tests/fixtures/lightcraft/look)."""
    if name == "profiles.camera":
        return {"profiles": list(profiles.values())}
    from lapse import dng

    imported = []
    for path in params["paths"]:
        file = Path(path).name
        again = file in profiles
        if not again:
            with open(path, "rb") as stream:
                name = dng.read_tags(stream)[dng.PROFILE_NAME].data.rstrip(b"\0").decode("ascii")
            profiles[file] = {
                "id": f"dcp:lapse-{Path(file).stem}",
                "name": name,
                "cameraModel": "Lapse",
                "file": f"C:\\x\\library\\Profiles\\lapse-{file}",
            }
        entry = {k: profiles[file][k] for k in ("id", "name", "cameraModel")}
        imported.append({**entry, "existing": True} if again else entry)
    return {"failed": [], "imported": imported}


class Libraries:
    def __init__(
        self,
        footage: Path,
        make_image: Callable[[Path, str, int, int], None],
        record: Callable[[list, Path, list], None] = lambda args, cwd, outputs: None,
    ):
        self.footage = footage
        self.make_image = make_image  # (path, file name, long edge, quality)
        self.record = record  # gets each exported frame in the shape of an old `render` call
        self.libraries: dict[str, dict[str, Any]] = {}
        self.exports: list[dict[str, Any]] = []
        self.legacy: list[list[Any]] = []
        self.scripts: list[tuple[str, list[dict[str, Any]]]] = []  # (library, commands)
        self.environments: list[dict[str, str]] = []
        self.lock = threading.Lock()
        self.running = self.peak = 0
        self.fail_export: Callable[[Path], bool] = lambda path: False
        self.tamper: Callable[[str, dict], dict] = lambda file, settings: settings
        self.busy: str | None = None  # the library (folder name) that answers "already open"
        # called before each export with the script's arguments, its cancel check and the output
        # path (tests wait
        # here; raising `guard.RunCancelled` is the program being ended by a cancel)
        self.hold: Callable[[Any, Callable[[], bool] | None, Path], None] | None = None
        self.stderr = ""
        self.on_command: Callable[[str], None] | None = None  # called before each script command
        self.drop_last_export_line = False  # the program ends cleanly without its last line
        self.extra_line: dict | None = None  # one more result line after the first export
        self.reported_path: Callable[[Path], str] = str  # the path an export's result line names
        self.bad_script = False  # every script is refused as the program refuses a bad line
        self.unreadable: set[str] = set()  # photos `library.import` reports as failed
        self.drop_profiles = False  # `profile.import` imports nothing (LC-R20 item 1)

    def state(self, library: str) -> dict[str, Any]:
        return self.libraries.setdefault(
            library, {"photos": {}, "settings": {}, "selected": None, "autowrite": None}
        )

    def answer(
        self, args, on_line=None, env=None, cancelled=None, outputs=()
    ) -> subprocess.CompletedProcess | None:
        if not is_render_library(args):
            return None
        library = str(args[3])
        if self.busy is not None and Path(library).name == self.busy:
            message = (
                f"lightcraft-cli: {library}: This library is already open in lightcraft-cli "
                "0.23.0 (process 54496 on this computer). Close it there first.\n"
                "To use it from another program, start `lightcraft-cli mcp --library` instead.\n"
            )
            return subprocess.CompletedProcess(args, 1, b"", message.encode())
        if args[4] == "--script":
            return self.script(args, library, on_line, env, cancelled, list(outputs))
        result = self.command(library, args[4], json.loads(args[5]) if len(args) > 5 else {})
        envelope = {"ok": True, "result": result}
        return subprocess.CompletedProcess(args, 0, (json.dumps(envelope) + "\n").encode(), b"")

    def command(self, library: str, name: str, params: dict) -> Any:
        state = self.state(library)
        if name == "library.xmpPreferences":
            if "autoWrite" in params:
                state["autowrite"] = params["autoWrite"]
            return {"autoWrite": state["autowrite"], "naming": "stem"}
        if name == "library.source":  # what the user switched to in LightCraft: kept by the library
            state["view"] = params["kind"]
            return {"source": params}
        if name == "catalog.query":
            photos = sorted(state["photos"].items())
            listed = [{"id": i, "fileName": n} for i, n in photos]
            return catalog_answer(listed, params, state.get("view", "all"))
        if name == "library.import":
            imported, failed = [], []
            for path in params["paths"]:
                if Path(path).name in self.unreadable:  # LightCraft cannot open the photo
                    failed.append([path, "the file is cut short"])
                    continue
                number = len(state["photos"]) + 1
                state["photos"][number] = Path(path).name
                imported.append(number)
            return {
                "imported": imported,
                "duplicates": [],
                "failed": failed,
                "scanned": len(imported),
                "sidecars": 0,
            }
        if name in ("profile.import", "profiles.camera"):
            if self.drop_profiles and name == "profile.import":
                return {"failed": [], "imported": []}
            return profile_command(state.setdefault("profiles", {}), name, params)
        if name == "develop.reset":
            return {"reset": len(params.get("ids", []))}
        if name == "library.select":
            state["selected"] = params["ids"][0]
            return {"selected": params["ids"]}
        if name == "develop.merge":
            state["settings"][state["selected"]] = json.loads(json.dumps(params["settings"]))
            return {}
        if name == "develop.get":
            photo = params["id"]
            file = state["photos"][photo]
            return self.tamper(file, json.loads(json.dumps(state["settings"][photo])))
        raise AssertionError(f"the stand-in does not know {name}")

    def script(
        self, args, library: str, on_line, env, cancelled, outputs
    ) -> subprocess.CompletedProcess:
        text = Path(args[5]).read_text(encoding="utf-8")
        if self.bad_script:  # a line that is not JSON: no stdout at all, the file and line named
            message = f"lightcraft-cli: {args[5]}: line 3: not a JSON object\n"
            return subprocess.CompletedProcess(args, 1, b"", message.encode())
        commands = [json.loads(line) for line in text.splitlines()]
        with self.lock:
            self.scripts.append((library, commands))
            if any(c["command"] == "app.export" for c in commands):
                self.environments.append(dict(env or {}))
            self.running += 1
            self.peak = max(self.peak, self.running)
        lines = []
        try:
            for index, item in enumerate(commands):
                name, params = item["command"], item["params"]
                if cancelled is not None and cancelled():  # the program is ended by the cancel
                    raise guard.RunCancelled("cancelled")
                if self.on_command is not None:
                    self.on_command(name)
                line: dict[str, Any] = {"command": name, "ms": 1.5, "ok": True}
                try:
                    if name == "app.export":
                        self.export(library, params, line, args, cancelled, outputs)
                    else:
                        line["result"] = self.command(library, name, params)
                except (KeyError, AssertionError) as error:  # an id or a command that is not there
                    line = {"command": name, "error": f"{name}: {error}", "ok": False}
                if not line["ok"]:  # a failed line has no `ms` and no `result`
                    line = {"command": name, "error": line.get("error", "failed"), "ok": False}
                if (
                    self.drop_last_export_line
                    and index == len(commands) - 1
                    and name == "app.export"
                ):
                    break
                lines.append(json.dumps(line))
                if on_line is not None:
                    on_line(lines[-1])
                if self.extra_line is not None and index == 0 and name == "app.export":
                    lines.append(json.dumps(self.extra_line))
                    if on_line is not None:
                        on_line(lines[-1])
                if not line["ok"]:  # the script ends at the first command that fails
                    break
        finally:
            with self.lock:
                self.running -= 1
        failed = bool(lines) and not json.loads(lines[-1])["ok"]
        stdout = ("\n".join(lines) + "\n").encode()
        stderr = self.stderr + ("lightcraft-cli: 1 command(s) failed\n" if failed else "")
        return subprocess.CompletedProcess(args, 1 if failed else 0, stdout, stderr.encode())

    def export(self, library: str, params: dict, line: dict, args, cancelled, outputs) -> None:
        if self.hold is not None:
            self.hold(args, cancelled, Path(params["path"]))
        state = self.state(library)
        out = Path(params["path"])
        file = state["photos"][params["ids"][0]]
        if self.fail_export(out):
            line["ok"] = False
            line["error"] = f"cannot export {file}: the photo file is not there"
            return
        self.make_image(out, file, params["longEdge"], params["quality"])
        with self.lock:
            self.exports.append({**params, "file": file, "library": library})
            settings = out.parent.parent / "settings" / f"{Path(file).stem}.json"
            legacy = [
                "export",  # not the program: an exported frame, recorded like a `render` call
                "render",
                self.footage / file,
                "-o",
                out,
                "--settings",
                settings,
                "--size",
                str(params["longEdge"]),
                "--quality",
                str(params["quality"]),
            ]
            self.legacy.append(legacy)
            self.record(legacy, out.parent.parent, outputs)
        size = out.stat().st_size if out.exists() else 0
        line["result"] = {
            "bytes": size,
            "files": [
                {
                    "path": self.reported_path(out),
                    "bytes": size,
                    "height": params["longEdge"] * 9 // 16,
                }
            ],
        }


class LibraryRunner:
    """A stand-in for `guard.run` that answers the render libraries alone, for tests of
    `render_frames` and its callers. `calls` are the exported frames in the shape of an old
    `render` call, `(args, {"outputs": [...], "cwd": ...})`; `all_calls` is every call and `runs`
    the script runs `(args, kwargs)`. `delay` slows each export, `exit_code` not 0 makes every
    export fail, `write=False` answers success with no file, `hook(args, cancelled)` runs before
    each export."""

    def __init__(self, delay=0.0, exit_code=0, write=True, hook=None, footage=Path("footage")):
        self.calls: list[tuple[list, dict]] = []
        self.all_calls: list[list] = []
        self.runs: list[tuple[list, dict]] = []
        self.delay, self.exit_code, self.write, self.user_hook = delay, exit_code, write, hook
        self.libraries = Libraries(footage, self.make_image, self.record)
        self.libraries.fail_export = lambda out: self.exit_code != 0
        self.libraries.hold = self.hold
        self.image = b"jpg\xff\xd9"  # ends as a JPEG does (`is_current`)

    @property
    def peak(self) -> int:
        return self.libraries.peak

    @property
    def running(self) -> int:
        return self.libraries.running

    def make_image(self, out: Path, file: str, long_edge: int, quality: int) -> None:
        if self.write:
            out.write_bytes(self.image)

    def record(self, args, cwd, outputs) -> None:
        """An exported frame: the outputs are the ones the script run was declared with."""
        self.calls.append((args, {"outputs": list(outputs), "cwd": cwd}))

    def hold(self, args, cancelled, out) -> None:
        if self.user_hook:
            self.user_hook(args, cancelled)
        if self.delay:
            time.sleep(self.delay)

    def render_calls(self) -> list:
        return self.calls

    def __call__(self, args, *, outputs, cwd, cancelled=None, env=None, on_line=None):
        self.all_calls.append(list(args))
        for output in outputs:  # what `guard.run` does first: the declared outputs are checked
            guard.check_write(output)
        self.runs.append((list(args), {"outputs": list(outputs), "cwd": cwd}))
        answered = self.libraries.answer(args, on_line, env, cancelled, outputs)
        if answered is None:
            raise AssertionError(f"unexpected program call: {args}")
        return answered


# --- the other programs of the fixed profile: `render` for the fit and the DNG, `calibrate` ----


def dng_tags(second: bool = False) -> dict:
    """The tags a reference DNG has (spec 12 §1.3), with small made-up values."""
    import struct

    from lapse import dng

    def srational(values):
        flat = []
        for value in values:
            flat += [round(value * 10000), 10000]
        return dng.Tag(dng.SRATIONAL, len(values), struct.pack(f"<{len(flat)}i", *flat))

    def short(value):
        return dng.Tag(dng.SHORT, 1, struct.pack("<H", value))

    tags = {
        dng.COLOR_MATRIX_1: srational([0.1 * i for i in range(9)]),
        dng.CALIBRATION_ILLUMINANT_1: short(21),
        dng.FORWARD_MATRIX_1: srational([0.2 * i for i in range(9)]),
        dng.PROFILE_HUE_SAT_MAP_DIMS: dng.Tag(dng.LONG, 3, struct.pack("<3I", 72, 5, 5)),
        dng.PROFILE_HUE_SAT_MAP_DATA_1: dng.float_tag([0.5, 1.0, 1.0] * 4),
        dng.PROFILE_HUE_SAT_MAP_ENCODING: dng.Tag(dng.LONG, 1, struct.pack("<I", 1)),
        dng.BASELINE_EXPOSURE: srational([0.25]),
    }
    if second:
        tags[dng.COLOR_MATRIX_2] = srational([0.3 * i for i in range(9)])
        tags[dng.CALIBRATION_ILLUMINANT_2] = short(17)
        tags[dng.FORWARD_MATRIX_2] = srational([0.4 * i for i in range(9)])
    return tags


LOOK_FIXTURES = Path(__file__).parent / "fixtures" / "lightcraft" / "look"


def recorded_lines(name: str, start: str) -> list[str]:
    """The lines of a recorded stderr file (tests/fixtures/lightcraft/look) that start with
    ``start``: information lines as the real program prints them around the fit line."""
    text = (LOOK_FIXTURES / name).read_text(encoding="utf-8")
    return [line + "\n" for line in text.splitlines() if line.startswith(start)]


CATALOG_DEFAULT_LIMIT = 200  # photos `catalog.query` returns without `limit` (0.23.0)


def catalog_answer(photos: list[dict], params: dict, view: str = "all") -> dict:
    """What the real `catalog.query` answers (spec 12 §1.3): without `filter` only the library's
    "current view" (``view``, changed by `library.source`, kept in `view.json`: "all" or e.g.
    "picks", which holds none of these photos), without `limit` only 200 photos, and `total` is
    how many photos matched."""
    shown = photos if "filter" in params or view == "all" else []
    return {"photos": shown[: params.get("limit", CATALOG_DEFAULT_LIMIT)], "total": len(shown)}


def fit_line(seed: int, available: bool = False, complete: bool = True) -> str:
    """One `[profile]` fit line with a 3x3 matrix and 32 knots of a curve that depends on ``seed``;
    an incomplete one has the identity matrix and `hue/sat table false`, as the real one has."""
    knots = ",".join(
        f"[{0.002 * 1.25**i:.5f},{min(0.98, 0.0012 * 1.3**i * (1 + 0.01 * seed)):.5f}]"
        for i in range(32)
    )
    matrix = "[[3.81,-2.74,-0.07],[-0.5,2.1,-0.6],[0.01,-0.9,1.89]]"
    if not complete:
        matrix = "[[1.0,0.0,0.0],[0.0,1.0,0.0],[0.0,0.0,1.0]]"
    return (
        f"[profile] Arw camera look: {matrix}, "
        f"CameraTone {{ knots: [{knots}], chroma: [0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8] }}, "
        f"hue/sat table {str(complete).lower()}, "
        f"camera profile available {str(available).lower()}, "
        "DRO tone replaced false\n"
    )


class LookPrograms:
    """`render` without settings (the fit of the probe renders, the DNG) and `calibrate` as the
    real program answers them (spec 12 §1.3). Knobs: ``builtin`` (a profile of the camera is
    built in), ``refused``/``partial``/``partial_plain``/``without_jpeg`` (sets of file names),
    ``usable`` (photos `calibrate` needs, per model), ``models`` (file name -> camera model,
    default ILCE)."""

    def __init__(self, make_image: Callable[[Path, str, int, int], None]):
        self.make_image = make_image
        self.builtin = False
        self.refused: set[str] = set()
        self.partial: set[str] = set()
        self.partial_plain: set[str] = set()  # partial only without calibrate's colours
        self.without_jpeg: set[str] = set()
        self.fit_text: Callable[[str], str] | None = None  # what the fit prints instead
        self.dng_fails = False
        self.map_only_if_complete = False  # a DNG of a partial photo lacks the hue/sat map tags
        self.dng_tags = dng_tags()
        self.calibrated_models: set[str] | None = None  # None: every model with >= 5 photos
        self.renders: list[dict[str, Any]] = []  # file, out, env of each probe or DNG render
        self.calibrations: list[list[str]] = []  # the photo names each `calibrate` got
        self.lock = threading.Lock()
        self.model_of: Callable[[str], str] = lambda file: "ILCE"

    def render(self, args, env) -> subprocess.CompletedProcess:
        out = Path(args[args.index("-o") + 1])
        file = Path(args[2]).name
        env = dict(env or {})
        with self.lock:
            self.renders.append({"file": file, "out": out, "env": env})
        if out.suffix == ".dng":
            if self.dng_fails:
                return subprocess.CompletedProcess(args, 1, b"", b"boom")
            from lapse import dng

            tags = dict(self.dng_tags)
            if self.map_only_if_complete and file in self.partial:
                for tag in dng.HUE_SAT_TAGS:
                    del tags[tag]
            out.write_bytes(dng.assemble(tags, b"II*\x00"))
            return subprocess.CompletedProcess(args, 0, b"", b"")
        self.make_image(out, file, 960, 90)
        text = ""
        if file not in self.without_jpeg and env.get("LIGHTCRAFT_PROFILE") == "1":
            seed = int("".join(c for c in file if c.isdigit()) or 0)
            # the information lines of a real render: clipped pixels, the toe, the holdout
            text += "".join(
                recorded_lines("dawn-plain-00.stderr.txt", "[profile] camera look:")[:1]
            )
            if file in self.refused:  # one refused attempt, then a complete fit (it is no verdict)
                text += "".join(
                    recorded_lines("sunset-plain-00.stderr.txt", "[profile] camera look: fitted")[
                        :1
                    ]
                )
            applied = Path(env.get("LIGHTCRAFT_CAMERA_PROFILES", "")).glob("*.json")
            available = self.builtin or bool(list(applied))
            incomplete = file in self.partial or (file in self.partial_plain and not available)
            if incomplete:
                text += "".join(
                    recorded_lines("moonset-plain-00.stderr.txt", "[profile] camera look partial")
                )
            text += fit_line(seed, available, complete=not incomplete)
            if self.fit_text is not None:
                text = self.fit_text(file)
        return subprocess.CompletedProcess(args, 0, b"", text.encode())

    def calibrate(self, args) -> subprocess.CompletedProcess:
        out = Path(args[args.index("--out") + 1])
        files = [Path(a) for a in args[args.index("--out") + 2 :]]
        with self.lock:
            self.calibrations.append([f.name for f in files])
        models = self.models_of(files)
        written = 0
        for model, count in models.items():
            if count >= 5 and (self.calibrated_models is None or model in self.calibrated_models):
                (out / f"{model}.json").write_text("{}", encoding="utf-8")
                written += 1
        code = 0 if written else 1
        return subprocess.CompletedProcess(args, code, b"", b"")

    def models_of(self, files) -> dict[str, int]:
        counts: dict[str, int] = {}
        for file in files:
            model = self.model_of(file.name)
            counts[model] = counts.get(model, 0) + 1
        return counts
