"""Spec 19 (#292): the log files and the diagnostics package. The programs are real processes that
`guard.run` starts (a Python script in place of `lightcraft-cli`), so the log is a user's log."""

import atexit
import errno
import json
import logging
import pathlib
import re
import subprocess
import sys
import threading
import time
import zipfile
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import quote

import pytest

import lapse.__main__ as entry
from lapse import diagnostics, guard, headless, lightcraft, lock, sequence_cache, ui_session
from lapse.core.meter import decode_frame
from lapse.diagnostics import start  # the real one: conftest switches it off for `main`
from lapse.fixed_look import pick_probes, pick_samples
from lapse.lightcraft import LightCraftConfig
from lapse.project import create
from lapse.tasks import QueueDispatcher, TaskScheduler
from lapse.ui_state import size_text
from tests.test_held_folder import holder
from tests.test_load_folder import Rig as LoadRig
from tests.test_load_folder import make_folder
from tests.test_run import Rig

CONFIG = LightCraftConfig(cli=None, app=None, missing=())
NAME = "Ann Lee's 张三"
SHORT_NAME = "ANNLEE~1"
LATITUDE = "[35, 21, 163/5]"
CLI = """
import json, os, sys
from pathlib import Path
from PIL import Image
from tests.lc_libraries import LookPrograms
args = sys.argv[1:]


def make_image(out, file, long_edge, quality):
    Image.new("RGB", (96, 64), (120, 120, 120)).save(out)


if args[0] == "--version":
    print("lightcraft-cli " + {version!r})
elif args[0] == "render":
    if Path(args[1]).stem in {bad}:
        print("lightcraft-cli: " + args[1] + ": not a readable photo", file=sys.stderr)
        raise SystemExit(1)
    done = LookPrograms(make_image).render(["cli", *args], os.environ)
    sys.stderr.write(done.stderr.decode())
elif args[0] == "calibrate":
    LookPrograms(make_image).calibrate(["cli", *args])
else:
    result = {{"library.xmpPreferences": {{"autoWrite": False, "naming": "stem"}},
        "library.import": {{"imported": [7], "duplicates": [], "failed": [], "scanned": 1,
            "sidecars": 0}},
        "catalog.query": {{"photos": [], "total": 0}},
        "develop.get": json.loads(Path({base!r}).read_text(encoding="utf-8"))["result"]}}
    print(json.dumps({{"ok": True, "result": result.get(args[3], {{}})}}))
"""


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """The home folder of a user whose name has a space, an apostrophe and Chinese."""
    folder = tmp_path / NAME
    folder.mkdir()
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(folder))
    monkeypatch.setenv("LOGNAME", "annlee")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(folder / "no-cli.exe"))
    diagnostics.about.cache_clear()
    yield folder
    diagnostics.about.cache_clear()
    guard.reset()


@pytest.fixture
def logging_on():
    """`start`, undone after the test."""
    hooks = sys.excepthook, threading.excepthook
    start(["run", "x"])
    wait_for("LightCraft programs")
    yield logging.getLogger("lapse.test")
    sys.excepthook, threading.excepthook = hooks
    atexit.unregister(logging.getLogger("lapse.diagnostics").info)
    for name in ("lapse", "mcp", "asyncio"):
        logger = logging.getLogger(name)
        for handler in [h for h in logger.handlers if isinstance(h, diagnostics.LogFiles)]:
            logger.removeHandler(handler)
    logging.getLogger("lapse").setLevel(logging.NOTSET)
    logging.getLogger("lapse").propagate = True


def raw_log():
    return "".join(f.read_text(encoding="utf-8") for f in diagnostics._log_files())


def wait_for(text):
    until = time.monotonic() + 20
    while text not in raw_log():
        assert time.monotonic() < until, raw_log()
        time.sleep(0.02)


def packaged():
    """The text of the package, every file of it."""
    return "\n".join(content.decode("utf-8") for _, content in diagnostics.package())


# DIAG-AC1


def test_the_oldest_log_file_goes_when_the_size_is_reached(logging_on, monkeypatch):
    real, count = time.strftime, iter(range(100, 1000))
    monkeypatch.setattr(
        diagnostics.time,
        "strftime",
        lambda form, *when: f"lapse-3{next(count)}.log" if "lapse" in form else real(form, *when),
    )
    monkeypatch.setattr(diagnostics, "FILE_BYTES", 2000)
    for i in range(300):
        logging_on.info("record %d %s", i, "x" * 100)
    files = diagnostics._log_files()
    assert len(files) == diagnostics.FILES
    assert sum(f.stat().st_size for f in files) <= diagnostics.FILES * 2300
    assert "record 299 " in files[-1].read_text(encoding="utf-8")
    assert "record 0 " not in raw_log() and "record 200 " not in raw_log()


def test_a_log_that_cannot_be_written_changes_nothing(logging_on, monkeypatch, capfd):
    def full(*args):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(guard, "append_text", full)
    logging_on.error("lost")
    monkeypatch.undo()
    assert capfd.readouterr() == ("", "")


def test_the_folder_may_be_deleted_while_the_program_runs(logging_on):
    logging_on.info("one")
    for file in diagnostics._log_files():
        file.unlink()
    diagnostics.logs_dir().rmdir()
    logging_on.info("two")  # finds the folder gone
    logging_on.info("three")
    assert "three" in raw_log()


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_what_nothing_caught_is_logged(logging_on, capsys):
    try:
        raise ValueError("the reason")
    except ValueError as error:
        sys.excepthook(ValueError, error, error.__traceback__)
    args = ZeroDivisionError, ZeroDivisionError("division by zero"), None, None
    threading.excepthook(threading.ExceptHookArgs(args))
    log = raw_log()
    assert "Traceback" in log and "ValueError: the reason" in log and "ZeroDivisionError" in log
    assert "the reason" in capsys.readouterr().err  # reported as before


class Shoot:
    """A folder of stand-in photos and `lapse run` over it, LightCraft being a real process."""

    def __init__(self, tmp_path, monkeypatch, bad=()):
        self.folder = tmp_path / "20261012 富士山"
        self.folder.mkdir()
        for i in range(4, 12):  # one run of frames, no gap (tests/test_run.py)
            (self.folder / f"DSC{i:04d}.ARW").write_bytes(b"not a raw file")
        self.output = tmp_path / "out.mp4"
        self.rig = Rig(self.folder)
        self.bad = {f"DSC{i:04d}" for i in bad}
        base = Path(__file__).parent / "fixtures" / "lightcraft" / "develop_get_custom.json"
        script = tmp_path / "cli.py"
        version = lightcraft.EXPECTED_VERSION
        script.write_text(
            CLI.format(bad=self.bad or "()", base=str(base), version=version), encoding="utf-8"
        )
        self.script = script
        self.renders = 0
        self.cancel_after = None
        monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
        monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))  # for `tests.`
        # the render libraries of 0.23.0 are answered in this process (their state is in memory);
        # the version, the probe renders and `calibrate` are real programs, and so is the program
        # that fails when a photo cannot be rendered
        self.rig.render_libraries.fail_export = lambda out: out.stem in self.bad
        self.rig.render_libraries.hold = self.exporting

        def runner(args, **kwargs):
            if args[1] in ("--version", "calibrate") or (
                args[1] == "render" and "--settings" not in args
            ):
                return guard.run([sys.executable, script, *args[1:]], **kwargs)
            return self.rig(args, **kwargs)

        self.runner = runner
        monkeypatch.setattr(entry, "run_headless", self.run_headless)

    def exporting(self, args, cancelled, out):
        """Before each export of a render library: counted, and a photo that cannot be rendered is
        also started as the real program, which fails and says so."""
        self.renders += 1
        if out.stem in self.bad:
            photo = self.folder / f"{out.stem}.ARW"
            program = [sys.executable, self.script, "render", photo, "-o", out]
            guard.run(program, outputs=[out.parent], cwd=out.parent.parent)

    def reader(self, path):
        return self.rig.reader(path) | {"GPS GPSLatitude": LATITUDE}

    def decoder(self, path):
        return decode_frame(path) if Path(path).stem in self.bad else self.rig.decoder(path)

    def run_headless(self, options, **kwargs):
        if self.cancel_after is not None:
            kwargs["cancelled"] = lambda: self.renders >= self.cancel_after
        return headless.run_headless(
            options, reader=self.reader, decoder=self.decoder, runner=self.runner, **kwargs
        )

    def run(self, to_step):
        return entry.main(["run", str(self.folder), "-o", str(self.output), "--to", str(to_step)])


def test_a_run_logs_the_versions_the_steps_and_the_programs(logging_on, tmp_path, monkeypatch):
    shoot = Shoot(tmp_path, monkeypatch)
    assert shoot.run(5) == 0
    text = packaged()
    assert re.search(r"Lapse \d.*\nPython 3\.12.*\nSystem: .*\nLightCraft ", text)
    for step in range(1, 6):
        assert re.search(rf"step {step} .+: start\n", text)
        assert re.search(rf"step {step} .+: done after \d+\.\d s\n", text)
    # the real programs: the version, the probe renders of the fixed profile (twice: plain, then
    # with the calibrated profile), the reference's DNG and `calibrate`
    probes = len(pick_probes(pick_samples([(i, f"DSC{i:04d}.ARW") for i in range(4, 12)])))
    assert len(re.findall(r"program exit 0 after .*'render', .*DSC\d{4}\.ARW", text)) == (
        2 * probes + 1
    )
    assert re.search(r"program exit 0 after .*'--version'", text)
    assert re.search(r"program exit 0 after .*'calibrate'", text)
    assert "35, 21" not in text and "163/5" not in text and NAME not in text


def test_a_process_that_fails_at_once_still_logs_the_versions_and_its_end(tmp_path):
    photos, project = tmp_path / "photos", tmp_path / "proj"
    photos.mkdir()
    (photos / "DSC0001.ARW").write_bytes(b"raw")
    guard.init([photos])
    (tmp_path / "other").mkdir()
    create(project, tmp_path / "other")  # of another folder: step 1 fails at once
    command = [sys.executable, "-m", "lapse", "run", photos, "--project", project]
    command += ["-o", tmp_path / "x.mp4"]
    done = subprocess.run(command, capture_output=True, cwd=Path(__file__).parent.parent)
    assert done.returncode == 1, done
    log = raw_log()
    assert "LightCraft programs" in log and log.rstrip().endswith("lapse.diagnostics: ended")
    assert re.search(r"ERROR .*exit 1, step_failed: .*\nTraceback", log)
    assert len(done.stderr.decode("utf-8").splitlines()) == 1, done.stderr  # the reason, once


# DIAG-AC2


def test_the_package_has_no_user_name_no_position_and_no_picture(logging_on, tmp_path, home):
    path = f"C:\\Users\\{NAME}\\Pictures\\Mt Fuji\\DSC0001.ARW"
    picture = "/9j/4AAQSkZJRgABAQ" + "A" * 400
    for line in (
        path,
        path.replace("\\", "/"),
        repr(path),
        json.dumps(path),
        json.dumps({"error": json.dumps(path)}),
        ascii(path),
        repr(path.encode()),
        "file:///" + quote(path.replace("\\", "/")),
        f"D:/shoots/{NAME.upper()}_2026/a.ARW and D:/{quote('of ' + NAME)}/b.ARW",
        f"C:\\Users\\{SHORT_NAME}\\AppData and \\\\annlee-pc\\share",
        "C:\\\\Users\\\\" + "Bob" + "\\\\x",
        f"GPSLatitude={LATITUDE} longitude: 138.7278",
        f"Not allowed to load resource: data:image/jpeg;base64,{picture}",
    ):
        logging_on.error("%s", line)
    target = tmp_path / "package.zip"
    diagnostics.save_package(target, diagnostics.package())
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        contents = [archive.read(name) for name in names]
    assert names[0] == "about.txt" and all(re.fullmatch(r"lapse-.*\.log", n) for n in names[1:])
    assert len(names) > 1
    for content in contents:
        text = content.decode("utf-8")
        assert not re.search(r"(?<!c)ann|lee's|bob|张|三|5f20|4e09|%e5|xe5", text, re.IGNORECASE), (
            text
        )
        for value in ("35, 21", "163/5", "138.7278", "/9j/", "AAAA"):
            assert value not in text
    assert text.count("DSC0001.ARW") == 8 and text.count("Mt Fuji") == 7  # one is a URL
    assert text.count("<user>") >= 14
    assert NAME in raw_log()  # only the package is changed


@pytest.mark.parametrize(
    ("name", "folders", "other_words"),
    [
        ("张三", ["张三2026", "fuji张三", "of张三abc", "张三的照片"], []),
        ("ann", ["Ann2026", "2026ann", "AnnPhotos", "FujiAnn", "张ann"], ["Annapurna", "Joann"]),
        ("user1", ["user1的照片", "User1Photos"], ["user12"]),
        ("Иван", ["Иван", "ИВАН2026", "иван的照片"], []),
        ("Émile", ["Émile", "émile2026"], []),
    ],
)
def test_the_user_name_goes_whatever_stands_next_to_it(
    tmp_path, monkeypatch, name, folders, other_words
):
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(tmp_path / name))
    monkeypatch.setenv("LOGNAME", name)
    paths = [f"D:/照片/{folder}/a.ARW" for folder in folders]
    ways = (str, json.dumps, quote, lambda path: repr(path.encode()))
    lines = [way(path) for path in paths for way in ways]
    diagnostics.logs_dir().mkdir(parents=True)
    log = diagnostics.logs_dir() / "lapse-1.log"
    log.write_text("\n".join(lines + other_words), encoding="utf-8")
    kept = dict(diagnostics.package())["lapse-1.log"].decode("utf-8").splitlines()
    assert [line for line in kept[: len(lines)] if line.count("<user>") != 1] == []
    assert kept[len(lines) :] == other_words  # a longer word is left alone


@pytest.mark.parametrize(("home", "account"), [("李mark", "mark"), ("mark李", "mark")])
def test_a_name_that_holds_the_other_one_goes_whole(tmp_path, monkeypatch, home, account):
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(tmp_path / home))
    monkeypatch.setenv("LOGNAME", account)
    diagnostics.logs_dir().mkdir(parents=True)
    (diagnostics.logs_dir() / "lapse-1.log").write_text(f"D:/{home}/x", encoding="utf-8")
    assert dict(diagnostics.package())["lapse-1.log"] == b"D:/<user>/x"


# DIAG-AC3: the step and the reason can be read from the package alone


def test_a_wrong_lightcraft_path(logging_on, tmp_path, monkeypatch):
    shoot = Shoot(tmp_path, monkeypatch)
    shoot.runner = guard.run  # the path itself is started
    assert shoot.run(5) == 1
    text = packaged()
    assert re.search(r"step 3 .+: failed after .* FileNotFoundError", text)
    assert re.search(r"program FileNotFoundError.*lightcraft-cli", text)
    assert "Traceback" in text


def test_a_damaged_photo(logging_on, tmp_path, monkeypatch):
    # not one of the probes of the fixed profile (DSC0004, 0007, 0010): a probe that fails ends
    # step 3 with the profile's own error
    shoot = Shoot(tmp_path, monkeypatch, bad=[6])
    assert shoot.run(5) == 1
    text = packaged()
    assert re.search(r"cannot decode .*DSC0006\.ARW: LibRaw", text)
    assert re.search(r"step 5 \S+: failed after .* LightCraftRenderError: .*DSC0006", text)
    assert re.search(r"program exit 1 .*\n.*DSC0006\.ARW: not a readable photo", text)


def test_a_full_disk(logging_on, tmp_path, monkeypatch):
    shoot = Shoot(tmp_path, monkeypatch)
    assert shoot.run(4) == 0
    real = pathlib.Path.write_text

    def write_text(self, *args, **kwargs):
        if self.suffix == ".stamp":  # written by the guard after each render
            raise OSError(errno.ENOSPC, "No space left on device", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "write_text", write_text)
    assert shoot.run(5) == 1
    text = packaged()
    assert re.search(r"step 5 \S+: failed after .* InsufficientSpaceError", text)
    assert "No space left on device" in text


def test_a_cancel(logging_on, tmp_path, monkeypatch):
    shoot = Shoot(tmp_path, monkeypatch)
    shoot.cancel_after = 3
    assert shoot.run(5) == 130
    text = packaged()
    assert re.search(r"step 5 \S+: cancelled after", text)
    assert re.search(r"step 4 .+: done after", text) and "failed after" not in text


def full(*args, **kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


@pytest.mark.parametrize(
    ("what", "end"),
    [
        ("nothing", r"done after \d+\.\d s"),
        ("cancel", r"cancelled after .*"),
        ("held", r"failed after .* _Held: .+"),
        ("lock", r"failed after .* _LoadRefused: .*不能写入.*"),
        ("metering", r"failed after .* OSError: .*No space left.*"),
        ("project", r"failed after .* OSError: .*No space left.*"),
    ],
)
def test_the_window_logs_how_step_1_ended(tmp_path, monkeypatch, caplog, what, end):
    """Step 1 is `done` in the log only when it is done (DIAG-R2 item 2)."""
    caplog.set_level(logging.INFO, "lapse")
    rig = LoadRig(tmp_path)
    folder = make_folder(tmp_path, "shoot", 4)
    held = holder(folder, tmp_path) if what == "held" else nullcontext()
    if what == "cancel":
        rig.decoder.on_call = lambda count: count == 2 and rig.session.cancel_step(1)
    elif what in ("lock", "metering", "project"):
        module, writer = {
            "lock": (lock, "create_text"),
            "metering": (sequence_cache, "write_text"),
            "project": (ui_session, "save"),
        }[what]
        monkeypatch.setattr(module, writer, full)
    with held:
        assert rig.session.load_folder(folder)
        rig.settle()
        done = rig.session.state(CONFIG)["steps"][0]["state_code"] == "done"
        rig.session.close()
    rig.scheduler.shutdown()
    ends = [m for m in caplog.messages if m.startswith("window step 1 ") and "start" not in m]
    assert len(ends) == 1 and re.fullmatch(rf"window step 1 \S+: {end}", ends[0]), ends
    assert done is (what == "nothing")


# DIAG-AC4


@pytest.fixture
def session(tmp_path):
    dispatcher = QueueDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = ui_session.Session(tmp_path / "recent.json", scheduler=scheduler)
    yield session
    session.close()
    scheduler.shutdown()


def dialog(session):
    return session.state(CONFIG)["diagnostics"]["dialog"]


def test_only_a_notice_that_reports_a_failure_offers_the_package(session, tmp_path):
    assert session.state(CONFIG)["diagnostics"] == {"offer": False, "dialog": None}
    assert not session.load_folder(tmp_path / "nothing here")
    assert session.state(CONFIG)["notice"] and not session.state(CONFIG)["diagnostics"]["offer"]
    data = tmp_path / "shoot" / ".lapse"
    data.mkdir(parents=True)
    (data.parent / "DSC0001.ARW").write_bytes(b"x")
    (data / "project.json").write_text("not JSON", encoding="utf-8")
    assert session.load_folder(data.parent)  # shown as damaged (PRJ-R11)
    assert session.state(CONFIG)["diagnostics"]["offer"]
    session.dismiss()
    assert not session.state(CONFIG)["diagnostics"]["offer"]


def test_a_failed_step_is_logged_and_offers_the_package(logging_on, session, tmp_path, monkeypatch):
    (tmp_path / "shoot").mkdir()
    (tmp_path / "shoot" / "DSC0001.ARW").write_bytes(b"x")

    def broken(*args, **kwargs):
        raise RuntimeError("the metering broke")

    monkeypatch.setattr(ui_session, "run_step1", broken)
    assert session.load_folder(tmp_path / "shoot")
    assert session._task.wait(10)
    session.scheduler._dispatcher.drain()
    assert session.state(CONFIG)["diagnostics"]["offer"]
    text = packaged()
    assert re.search(r"window step 1 .*: failed after .* RuntimeError: the metering broke", text)
    assert "Traceback" in text and re.search(r"notice: \S+: .*the metering broke", text)


def test_what_is_listed_is_what_is_saved_with_no_folder_loaded(logging_on, session, tmp_path):
    session.open_diagnostics()
    logging_on.info("after the list was made")
    listed = dialog(session)
    assert listed["tone"] == "plain" and "GPS" in listed["text"]
    target = tmp_path / "a b.zip"
    assert session.save_diagnostics(target)
    with zipfile.ZipFile(target) as archive:
        sizes = {i.filename: size_text(i.file_size) for i in archive.infolist()}
        assert not any(b"after the list" in archive.read(name) for name in sizes)
    assert {f["name"]: f["size"] for f in listed["files"]} == sizes and "about.txt" in sizes
    assert dialog(session)["tone"] == "ok" and dialog(session)["text"] == str(target)
    with pytest.raises(guard.GuardNotInitialisedError):  # still nothing else can be written
        guard.write_text(tmp_path / "x.txt", "x")
    session.close_diagnostics()
    assert dialog(session) is None


@pytest.mark.parametrize("loaded", [False, True])
def test_a_place_in_a_photo_folder_is_refused(session, tmp_path, loaded):
    photos = tmp_path / "shoot"
    (photos / "sub").mkdir(parents=True)
    (photos / "DSC0001.ARW").write_bytes(b"x")
    if loaded:
        guard.init([photos])
    session.open_diagnostics()
    for place in (photos / "a.zip", photos / "sub" / "a.zip"):
        assert not session.save_diagnostics(place)
        assert dialog(session)["tone"] == "warn" and "照片文件夹" in dialog(session)["text"]
    assert sorted(p.name for p in photos.rglob("*")) == ["DSC0001.ARW", "sub"]


def test_a_failed_save_keeps_the_old_file_and_says_why(session, tmp_path, monkeypatch):
    target = tmp_path / "old.zip"
    target.write_bytes(b"old")
    session.open_diagnostics()

    def full(self, data):
        with open(self, "wb") as file:
            file.write(data[:10])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(pathlib.Path, "write_bytes", full)
    assert not session.save_diagnostics(target)
    assert dialog(session)["text"] == "磁盘空间不足"
    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir() if "zip" in p.name] == ["old.zip"]


def test_the_command_lists_then_saves(tmp_path, capsys):
    target = tmp_path / "x.zip"
    assert entry.main(["diagnostics", str(target)]) == 0
    out = capsys.readouterr().out
    assert out.index("about.txt") < out.index(str(target)) and target.is_file()
    assert entry.main(["diagnostics", str(target)]) == 2  # never overwrites
    assert entry.main(["diagnostics", str(tmp_path / "x.txt")]) == 2
    (tmp_path / "shoot").mkdir()
    (tmp_path / "shoot" / "DSC0001.ARW").write_bytes(b"x")
    assert entry.main(["diagnostics", str(tmp_path / "shoot" / "x.zip")]) == 2
    assert entry.main(["diagnostics", str(tmp_path / "missing" / "x.zip")]) == 1
    assert capsys.readouterr().err.count("\n") == 4
    assert [p.name for p in tmp_path.rglob("*.zip")] == ["x.zip"]
