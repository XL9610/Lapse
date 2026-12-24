"""Issue #204: step 3 makes base.json first, `ensure_base` recovers a project whose first frame is
already in the project library, and a failed step gives an honest notice (LC-R10, LC-R11)."""

import copy
import json
import subprocess
from pathlib import Path

import pytest

from lapse import guard, ui_session
from lapse.lightcraft import (
    EXPECTED_VERSION,
    BaseRecoveryError,
    LightCraftCommandError,
    LightCraftConfig,
    LightCraftFormatError,
    PhotoNotImported,
)
from lapse.preview import TurnedPhotos
from lapse.project import create, ensure_base
from lapse.ui_session import failure_notice
from tests.lc_info import info_reply, no_profile
from tests.lc_libraries import catalog_answer

FIXTURE = Path(__file__).parent / "fixtures" / "lightcraft" / "camera_defaults_fuji_sunset.json"
RESULT = json.loads(FIXTURE.read_text(encoding="utf-8"))["result"]
NAMES = ("a.ARW", "b.ARW")
GRADED = "graded"


class StandIn:
    """A LightCraft CLI that keeps libraries (real folders with one file) and records every call.

    `fail` maps (library kind, command) to an exit code, "not-ok" (exit 0, `ok` false), or to an
    exception to raise; the kind is
    "tmp" for the throwaway library and "project" for `lightcraft-library`, the command is the
    CLI command, `xmp-write` or `xmp-read`.
    """

    def __init__(self, fail=None, autowrite_reads=False):
        self.libs: dict[str, dict] = {}
        self.calls: list[tuple[str, str, list]] = []
        self.fail = fail or {}
        self.autowrite_reads = autowrite_reads
        self.app_files: list = []

    @staticmethod
    def kind(library):
        name = Path(library).name
        return (
            "tmp" if name == "lightcraft-base-tmp" else "probe" if "migrate" in name else "project"
        )

    def state(self, library):
        known = self.libs.get(str(library))
        if known and known["photos"] and not (Path(library) / "library.sqlite").exists():
            del self.libs[str(library)]  # its files were removed: a new library is empty
        return self.libs.setdefault(str(library), {"photos": {}, "autoWrite": True})

    def __call__(self, args, **kwargs):
        info = info_reply(args)
        if info is not None:
            return info
        cli, library, command = args[0], args[3], args[4]
        if Path(cli).name == "app":
            self.app_files = [str(a) for a in args[3:]]
            self.calls.append(("app", "launch", [str(a) for a in args[3:]]))
            return subprocess.CompletedProcess(args, 0, b"", b"")
        library = Path(library)
        for output in kwargs["outputs"]:
            guard.check_write(output)
        kind = self.kind(library)
        payload = json.loads(args[5]) if len(args) > 5 else None
        name = command
        if command == "library.xmpPreferences":
            name = "xmp-write" if payload is not None else "xmp-read"
        self.calls.append((kind, name, [payload]))
        failure = self.fail.get((kind, name))
        if isinstance(failure, BaseException):
            raise failure
        if failure == "not-ok":
            out = json.dumps({"ok": False, "error": "library is locked"}) + "\n"
            return subprocess.CompletedProcess(args, 0, out.encode(), b"")
        if failure:
            return subprocess.CompletedProcess(args, failure, b"", b"")
        lib = self.state(library)
        result = {}
        if command == "library.xmpPreferences":
            if payload is not None:
                lib["autoWrite"] = payload["autoWrite"]
            result = {"autoWrite": self.autowrite_reads or lib["autoWrite"], "naming": "stem"}
            if self.autowrite_reads:
                result["autoWrite"] = True
        elif command == "library.import":
            result = {"imported": [], "duplicates": [], "failed": [], "scanned": 1, "sidecars": 0}
            for path in payload["paths"]:
                file = Path(path).name
                if file in lib["photos"]:
                    result["duplicates"].append(
                        {"existing": lib["photos"][file][0], "path": path, "reason": "path"}
                    )
                else:
                    ident = len(lib["photos"]) + 1
                    lib["photos"][file] = (ident, "default")
                    result["imported"].append(ident)
            library.mkdir(parents=True, exist_ok=True)
            (library / "library.sqlite").write_bytes(b"db")
            (library / "sub").mkdir(exist_ok=True)
            (library / "sub" / "x-wal").write_bytes(b"wal")
        elif command == "develop.reset":
            for file, (ident, _) in list(lib["photos"].items()):
                if ident in payload["ids"]:
                    lib["photos"][file] = (ident, "default")
        elif command == "develop.get":
            result = copy.deepcopy(RESULT)
        elif command == "catalog.query":
            listed = [{"id": i, "fileName": n} for n, (i, _) in lib["photos"].items()]
            result = catalog_answer(listed, payload or {})
        out = json.dumps({"ok": True, "result": result}) + "\n"
        return subprocess.CompletedProcess(args, 0, out.encode(), b"")

    def seed_project_library(self, project_dir, first):
        """The bad state: the first frame is in the project library, graded by the user."""
        library = project_dir / "lightcraft-library"
        library.mkdir(parents=True)
        (library / "library.sqlite").write_bytes(b"db")
        self.state(library)["photos"][first] = (1, GRADED)
        return library

    def project_calls(self):
        return [(n, p) for k, n, p in self.calls if k == "project"]


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "bin" / "cli"))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(tmp_path / "bin" / "app"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    footage = tmp_path / "footage"
    footage.mkdir()
    for name in NAMES:
        (footage / name).write_bytes(b"raw")
    project_dir = footage / ".lapse"
    guard.init([footage])
    guard.make_dir(project_dir)
    yield footage, project_dir
    guard.reset()


def listing(footage):
    return {
        p.relative_to(footage).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in footage.rglob("*")
        if ".lapse" not in p.relative_to(footage).parts
    }


def base_of(project_dir):
    return json.loads((project_dir / "base.json").read_text(encoding="utf-8"))


def test_recovery_reads_defaults_without_touching_the_project_library(setup):
    footage, project_dir = setup
    stand_in = StandIn()
    library = stand_in.seed_project_library(project_dir, "a.ARW")
    before = listing(footage)
    assert ensure_base(project_dir, footage / "a.ARW", runner=stand_in) == RESULT
    assert base_of(project_dir) == RESULT
    assert not (project_dir / "lightcraft-base-tmp").exists()
    assert not (project_dir / "base.json.tmp").exists()
    assert stand_in.state(library)["photos"] == {"a.ARW": (1, GRADED)}
    assert stand_in.project_calls() == [
        ("xmp-write", [{"autoWrite": False}]),
        ("xmp-read", [None]),
        ("library.import", [{"paths": [str(footage / "a.ARW")], "mode": "add"}]),
    ]
    tmp_calls = [n for k, n, _ in stand_in.calls if k == "tmp"]
    assert tmp_calls == [
        "xmp-write",
        "xmp-read",
        "library.import",
        "develop.reset",
        "photo.rate",
        "develop.get",
    ]
    assert listing(footage) == before
    assert not list(footage.rglob("*.xmp"))


def test_normal_path_is_unchanged_and_uses_no_throwaway(setup):
    footage, project_dir = setup
    stand_in = StandIn()
    assert ensure_base(project_dir, footage / "a.ARW", runner=stand_in) == RESULT
    assert [n for _, n, _ in stand_in.calls] == [
        "xmp-write",
        "xmp-read",
        "library.import",
        "develop.reset",
        "photo.rate",
        "develop.get",
    ]
    assert {k for k, _, _ in stand_in.calls} == {"project"}


def test_import_with_no_duplicates_keeps_the_old_error(setup):
    footage, project_dir = setup

    class Empty(StandIn):
        def __call__(self, args, **kwargs):
            done = super().__call__(args, **kwargs)
            if args[4] == "library.import":
                body = json.loads(done.stdout)
                body["result"]["imported"] = []
                return subprocess.CompletedProcess(args, 0, json.dumps(body).encode(), b"")
            return done

    with pytest.raises(LightCraftFormatError, match="已在图库中"):
        ensure_base(project_dir, footage / "a.ARW", runner=Empty())
    assert not (project_dir / "lightcraft-base-tmp").exists()


COMMANDS = [
    "xmp-write",
    "xmp-read",
    "library.import",
    "develop.reset",
    "photo.rate",
    "develop.get",
]


@pytest.mark.parametrize("failure", [1, "not-ok"])
@pytest.mark.parametrize("command", COMMANDS)
def test_failure_at_each_throwaway_command_leaves_nothing(setup, command, failure):
    """A command that failed is temporary: the error stays a `LightCraftCommandError` (retry)."""
    footage, project_dir = setup
    stand_in = StandIn(fail={("tmp", command): failure})
    library = stand_in.seed_project_library(project_dir, "a.ARW")
    before = listing(footage)
    with pytest.raises(LightCraftCommandError) as raised:
        ensure_base(project_dir, footage / "a.ARW", runner=stand_in)
    assert not isinstance(raised.value, BaseRecoveryError)
    assert not (project_dir / "lightcraft-base-tmp").exists()
    assert not (project_dir / "base.json").exists()
    assert stand_in.state(library)["photos"] == {"a.ARW": (1, GRADED)}
    assert listing(footage) == before


def test_a_throwaway_import_that_gives_a_duplicate_cannot_be_recovered(setup):
    footage, project_dir = setup

    class Duplicate(StandIn):
        def __call__(self, args, **kwargs):
            done = super().__call__(args, **kwargs)
            if self.kind(args[3]) == "tmp" and args[4] == "library.import":
                body = json.loads(done.stdout)
                body["result"]["duplicates"] = [{"existing": 9, "path": args[5], "reason": "path"}]
                body["result"]["imported"] = []
                return subprocess.CompletedProcess(args, 0, json.dumps(body).encode(), b"")
            return done

    stand_in = Duplicate()
    stand_in.seed_project_library(project_dir, "a.ARW")
    with pytest.raises(BaseRecoveryError):
        ensure_base(project_dir, footage / "a.ARW", runner=stand_in)
    assert not (project_dir / "lightcraft-base-tmp").exists()
    assert not (project_dir / "base.json").exists()


def test_cancel_in_recovery_stays_a_cancel_and_leaves_nothing(setup):
    footage, project_dir = setup
    stand_in = StandIn(fail={("tmp", "develop.get"): guard.RunCancelled()})
    stand_in.seed_project_library(project_dir, "a.ARW")
    with pytest.raises(guard.RunCancelled):
        ensure_base(project_dir, footage / "a.ARW", runner=stand_in)
    assert not (project_dir / "lightcraft-base-tmp").exists()
    assert not (project_dir / "base.json").exists()


def test_autowrite_not_false_is_refused_and_removed(setup):
    footage, project_dir = setup

    class Stuck(StandIn):
        def __call__(self, args, **kwargs):
            done = super().__call__(args, **kwargs)
            if self.kind(args[3]) == "tmp" and args[4] == "library.xmpPreferences":
                body = json.loads(done.stdout)
                body["result"]["autoWrite"] = True
                return subprocess.CompletedProcess(args, 0, json.dumps(body).encode(), b"")
            return done

    stand_in = Stuck()
    stand_in.seed_project_library(project_dir, "a.ARW")
    with pytest.raises(BaseRecoveryError):
        ensure_base(project_dir, footage / "a.ARW", runner=stand_in)
    assert [n for k, n, _ in stand_in.calls if k == "tmp"] == ["xmp-write", "xmp-read"]
    assert not (project_dir / "lightcraft-base-tmp").exists()


def test_autowrite_is_confirmed_before_the_throwaway_import(setup):
    footage, project_dir = setup
    stand_in = StandIn()
    stand_in.seed_project_library(project_dir, "a.ARW")
    ensure_base(project_dir, footage / "a.ARW", runner=stand_in)
    names = [n for k, n, _ in stand_in.calls if k == "tmp"]
    assert names.index("xmp-write") < names.index("xmp-read") < names.index("library.import")
    assert stand_in.calls[3][2] == [{"autoWrite": False}]


def test_a_stale_throwaway_is_removed_first(setup):
    footage, project_dir = setup
    stand_in = StandIn()
    stand_in.seed_project_library(project_dir, "a.ARW")
    stale = project_dir / "lightcraft-base-tmp"
    (stale / "old").mkdir(parents=True)
    (stale / "old" / "x.bin").write_bytes(b"x")
    assert ensure_base(project_dir, footage / "a.ARW", runner=stand_in) == RESULT
    assert not stale.exists()


def test_a_failed_removal_stores_nothing(setup, monkeypatch):
    footage, project_dir = setup
    stand_in = StandIn()
    stand_in.seed_project_library(project_dir, "a.ARW")

    def refuse(target):
        raise PermissionError("locked")

    with monkeypatch.context() as patch:
        patch.setattr(guard, "delete", refuse)
        with pytest.raises(LightCraftCommandError, match="临时图库没有删掉"):
            ensure_base(project_dir, footage / "a.ARW", runner=stand_in)
    assert not (project_dir / "base.json").exists()
    # a re-run removes the stale folder and succeeds
    assert ensure_base(project_dir, footage / "a.ARW", runner=stand_in) == RESULT
    assert not (project_dir / "lightcraft-base-tmp").exists()


def test_not_configured_calls_nothing(setup, monkeypatch):
    footage, project_dir = setup
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI")
    monkeypatch.setattr(
        "lapse.lightcraft.lightcraft_config", lambda: LightCraftConfig(None, None, ("cli",))
    )
    stand_in = StandIn()
    with pytest.raises(Exception, match="未配置"):
        ensure_base(project_dir, footage / "a.ARW", runner=stand_in)
    assert stand_in.calls == [] and not (project_dir / "base.json").exists()


# step 3 through run_job


def run_step3(setup, monkeypatch, stand_in, keys=NAMES):
    footage, project_dir = setup
    create(project_dir, footage)
    frames = [type("M", (), {"path": footage / n, "camera_model": "ILCE"}) for n in NAMES]
    monkeypatch.setattr(ui_session, "load_folder", lambda *a: type("F", (), {"frames": frames})())
    monkeypatch.setattr(ui_session.guard, "run", lambda args, **kw: stand_in(args, **kw))
    no_profile(monkeypatch)
    context = type("Context", (), {"cancelled": lambda self: False, "publish": lambda s, p: None})()
    job = ui_session.StepJob(3, footage, project_dir, None, tuple(keys))
    ui_session.run_job(job, context)


def test_step_three_makes_base_json_before_importing_the_keyframes(setup, monkeypatch):
    footage, project_dir = setup
    stand_in = StandIn()
    before = listing(footage)
    run_step3(setup, monkeypatch, stand_in)
    assert base_of(project_dir) == RESULT
    names = [n for _, n, _ in stand_in.calls]
    assert names.index("develop.get") < len(names) - 1
    keyframe_import = [i for i, (_, n, p) in enumerate(stand_in.calls) if n == "library.import"][1]
    assert names.index("develop.get") < keyframe_import
    assert stand_in.calls[keyframe_import][2][0]["paths"] == [str(footage / n) for n in NAMES]
    assert stand_in.calls[-1][:2] == ("app", "launch")
    assert stand_in.app_files == [str(footage / n) for n in NAMES]
    assert listing(footage) == before


def test_step_three_recovers_then_imports_the_keyframes(setup, monkeypatch):
    footage, project_dir = setup
    stand_in = StandIn()
    library = stand_in.seed_project_library(project_dir, "a.ARW")
    run_step3(setup, monkeypatch, stand_in)
    assert base_of(project_dir) == RESULT
    assert not (project_dir / "lightcraft-base-tmp").exists()
    assert stand_in.state(library)["photos"]["a.ARW"] == (1, GRADED)
    assert stand_in.state(library)["photos"]["b.ARW"][0] == 2
    assert stand_in.app_files == [str(footage / n) for n in NAMES]
    project_names = [n for k, n, _ in stand_in.calls if k == "project"]
    # the project library is only read for the key frame already in it (the check of LC-R16, a.ARW);
    # its defaults still come from the throwaway library and the reset is for b.ARW only
    assert project_names.count("develop.get") == 1
    assert [n for k, n, _ in stand_in.calls if k == "tmp"].count("develop.get") == 1
    assert project_names.count("develop.reset") == 1


def test_step_three_not_configured_calls_no_program(setup, monkeypatch):
    footage, project_dir = setup
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI")
    stand_in = StandIn()
    with pytest.raises(RuntimeError, match="未配置"):  # the existing path of edit_in_lightcraft
        run_step3(setup, monkeypatch, stand_in)
    assert stand_in.calls == [] and not (project_dir / "base.json").exists()


def test_a_step_three_failure_in_ensure_base_imports_nothing(setup, monkeypatch):
    footage, project_dir = setup
    stand_in = StandIn(fail={("project", "develop.get"): 1})
    with pytest.raises(LightCraftCommandError):
        run_step3(setup, monkeypatch, stand_in)
    assert [n for _, n, _ in stand_in.calls].count("library.import") == 1
    assert stand_in.calls[-1][1] == "develop.get"


# notices through the session

NOTICE_BASE = (
    "这个项目的第一张照片已经在 LightCraft 图库里，Lapse 没能另外读出它的相机默认参数。"
    "关掉 LightCraft，删除 .lapse 文件夹里的 lightcraft-library 文件夹，"
    "再从“LightCraft 编辑”重新开始（关键帧的调色会丢失）"
)
NOTICE_COMMAND = (
    "LightCraft 没有完成这个操作，可能还开着或图库正被占用。关掉 LightCraft 后可以再运行一次"
)
NOTICE_FORMAT = (
    "图库里的内容或 LightCraft 的回应不是 Lapse 预期的，再运行一次也不会好。"
    f"请确认 LightCraft 是 {EXPECTED_VERSION}，并先点“LightCraft 编辑”"
)


def causes():
    return [
        (
            ui_session.InsufficientSpaceError("磁盘空间不够", "C:", 1, 1),
            "步骤没有完成",
            "{N}没有完成：磁盘空间不够",
        ),
        (BaseRecoveryError("x library.import"), "读不到相机默认参数", NOTICE_BASE),
        (
            LightCraftCommandError("library.import: 退出码为 1"),
            "LightCraft 没有完成操作",
            NOTICE_COMMAND,
        ),
        (LightCraftFormatError("develop.get: 未知"), "LightCraft 的内容不对", NOTICE_FORMAT),
        (ValueError("boom"), "步骤没有完成", "{N}没有完成：boom。可以再运行一次"),
    ]


@pytest.mark.parametrize("step,name", [(4, "读回并过渡"), (3, "LightCraft 编辑")])
def test_notice_strings_through_the_session(tmp_path, monkeypatch, step, name):
    from tests.test_ui_session import Rig

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    footage = tmp_path / "footage"
    footage.mkdir()
    guard.init([footage])
    create(footage / ".lapse", footage)
    guard.reset()
    config = LightCraftConfig(cli=tmp_path / "cli", app=None, missing=())
    rig = Rig(tmp_path, config)
    cause = {}

    def work(job, context):
        raise cause["error"]

    rig.session.work = work
    assert rig.session.open_dir(footage / ".lapse")
    try:
        for error, title, text in causes():
            cause["error"] = ui_session.StepFailed(3, "读回", error) if step == 4 else error
            assert rig.session.run_step(step)
            rig.settle()
            notice = rig.session.notice
            assert notice == {"title": title, "text": text.format(N=name)}
            for banned in ("步骤 3", "步骤 4", "library.", "develop.", "catalog."):
                assert banned not in notice["text"]
            assert ("可以再运行一次" in notice["text"]) == (title in RETRY_TITLES or "boom" in text)
            rig.session.notice = None
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


RETRY_TITLES = ("LightCraft 没有完成操作",)


def test_the_retry_sentence_only_where_a_rerun_helps():
    for error, title, text in causes():
        notice = failure_notice(error, 4, ui_session.known_reason(error, None, False))
        assert ("可以再运行一次" in notice["text"]) == (title in RETRY_TITLES or "boom" in text)
        assert not any(w in notice["text"] for w in ("步骤 3", "步骤 4", "library.", "develop."))


def test_an_error_that_names_a_photo_is_shown_as_it_is():
    for error in (PhotoNotImported("DSC1.ARW empty"), TurnedPhotos("DSC1.ARW turned")):
        notice = failure_notice(error, 4, ui_session.known_reason(error, None, False))
        assert notice["text"] == f"读回并过渡没有完成：{error}"


def test_a_stepfailed_is_unwrapped_to_its_cause():
    wrapped = ui_session.StepFailed(3, "读回", BaseRecoveryError("x"))
    assert failure_notice(wrapped, 4, None)["title"] == "读不到相机默认参数"


@pytest.mark.parametrize("step", [3, 4])
def test_a_throwaway_that_cannot_be_deleted_gives_the_retry_notice(setup, monkeypatch, step):
    footage, project_dir = setup
    stand_in = StandIn()
    stand_in.seed_project_library(project_dir, "a.ARW")

    def locked(target):
        raise PermissionError("held open by LightCraft")

    monkeypatch.setattr(guard, "delete", locked)
    with pytest.raises(LightCraftCommandError) as raised:
        ensure_base(project_dir, footage / "a.ARW", runner=stand_in)
    error = raised.value
    notice = failure_notice(error, step, ui_session.known_reason(error, None, False))
    assert notice["title"] == "LightCraft 没有完成操作"
    assert "关掉 LightCraft" in notice["text"] and "再运行一次" in notice["text"]
    assert "删除" not in notice["text"] and "丢失" not in notice["text"]
    assert not (project_dir / "base.json").exists()
