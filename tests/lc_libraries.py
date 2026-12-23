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


class Libraries:
    def __init__(
        self,
        footage: Path,
        make_image: Callable[[Path, str, int, int], None],
        record: Callable[[list, Path], None] = lambda args, cwd: None,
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

    def state(self, library: str) -> dict[str, Any]:
        return self.libraries.setdefault(
            library, {"photos": {}, "settings": {}, "selected": None, "autowrite": None}
        )

    def answer(
        self, args, on_line=None, env=None, cancelled=None
    ) -> subprocess.CompletedProcess | None:
        if not is_render_library(args):
            return None
        library = str(args[3])
        if self.busy is not None and Path(library).name == self.busy:
            message = (
                f"lightcraft-cli: {library}: This library is already open in lightcraft-cli "
                "0.23.0 (process 54496 on this computer). Close it there first.\n"
            )
            return subprocess.CompletedProcess(args, 1, b"", message.encode())
        if args[4] == "--script":
            return self.script(args, library, on_line, env, cancelled)
        result = self.command(library, args[4], json.loads(args[5]) if len(args) > 5 else {})
        envelope = {"ok": True, "result": result}
        return subprocess.CompletedProcess(args, 0, (json.dumps(envelope) + "\n").encode(), b"")

    def command(self, library: str, name: str, params: dict) -> Any:
        state = self.state(library)
        if name == "library.xmpPreferences":
            if "autoWrite" in params:
                state["autowrite"] = params["autoWrite"]
            return {"autoWrite": state["autowrite"], "naming": "stem"}
        if name == "catalog.query":
            photos = sorted(state["photos"].items())
            return {"photos": [{"id": i, "fileName": n} for i, n in photos]}
        if name == "library.import":
            imported = []
            for path in params["paths"]:
                number = len(state["photos"]) + 1
                state["photos"][number] = Path(path).name
                imported.append(number)
            return {
                "imported": imported,
                "duplicates": [],
                "failed": [],
                "scanned": len(imported),
                "sidecars": 0,
            }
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

    def script(self, args, library: str, on_line, env, cancelled) -> subprocess.CompletedProcess:
        text = Path(args[5]).read_text(encoding="utf-8")
        commands = [json.loads(line) for line in text.splitlines()]
        with self.lock:
            self.scripts.append((library, commands))
            if any(c["command"] == "app.export" for c in commands):
                self.environments.append(dict(env or {}))
            self.running += 1
            self.peak = max(self.peak, self.running)
        lines = []
        try:
            for item in commands:
                name, params = item["command"], item["params"]
                line: dict[str, Any] = {"command": name, "ok": True}
                if name == "app.export":
                    self.export(library, params, line, args, cancelled)
                else:
                    line["result"] = self.command(library, name, params)
                lines.append(json.dumps(line))
                if on_line is not None:
                    on_line(lines[-1])
                if not line["ok"]:  # the script ends at the first command that fails
                    break
        finally:
            with self.lock:
                self.running -= 1
        stdout = ("\n".join(lines) + "\n").encode()
        return subprocess.CompletedProcess(args, 0, stdout, self.stderr.encode())

    def export(self, library: str, params: dict, line: dict, args, cancelled) -> None:
        if self.hold is not None:
            self.hold(args, cancelled, Path(params["path"]))
        state = self.state(library)
        out = Path(params["path"])
        file = state["photos"][params["ids"][0]]
        if self.fail_export(out):
            line["ok"] = False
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
            self.record(legacy, out.parent.parent)
        line["result"] = {"path": str(out)}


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
        self.image = b"jpg"

    @property
    def peak(self) -> int:
        return self.libraries.peak

    @property
    def running(self) -> int:
        return self.libraries.running

    def make_image(self, out: Path, file: str, long_edge: int, quality: int) -> None:
        if self.write:
            out.write_bytes(self.image)

    def record(self, args, cwd) -> None:
        self.calls.append((args, {"outputs": [Path(args[4])], "cwd": cwd}))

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
        answered = self.libraries.answer(args, on_line, env, cancelled)
        if answered is None:
            raise AssertionError(f"unexpected program call: {args}")
        return answered
