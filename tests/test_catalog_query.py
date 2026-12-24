"""`catalog.query` of 0.23.0 returns 200 photos without `limit` and only the library's "current
view" without `filter` (spec 12 §1.3): `lightcraft.query_catalog` is the one place that asks, and
the stand-ins answer as the real command does."""

import ast
import json
import subprocess
from pathlib import Path

import pytest

import lapse.__main__ as entry
from lapse import guard, headless, lightcraft
from lapse.lightcraft import CATALOG_LIMIT, LightCraftFormatError, query_catalog
from lapse.project import open_project
from tests.lc_libraries import catalog_answer
from tests.test_keyframes_graded import FIRST, LAST, exposures, go, grade, library, name  # noqa: F401
from tests.test_lc_base_end_to_end import _reset_guard, lib_rig  # noqa: F401
from tests.test_run import Rig, listing

ROOT = Path(__file__).resolve().parent.parent


def photos(count):
    return [{"id": i + 1, "fileName": f"DSC{i:04d}.ARW"} for i in range(count)]


def test_the_stand_in_answers_as_the_real_command_does():
    assert len(catalog_answer(photos(523), {})["photos"]) == 200
    assert catalog_answer(photos(523), {})["total"] == 523
    assert len(catalog_answer(photos(523), {"filter": {}, "limit": 2000})["photos"]) == 523
    # after `library.source {"kind": "picks"}`: nothing without a filter, also with a limit
    assert catalog_answer(photos(5), {}, "picks") == {"photos": [], "total": 0}
    assert catalog_answer(photos(5), {"limit": 2000}, "picks")["photos"] == []
    assert len(catalog_answer(photos(5), {"filter": {}}, "picks")["photos"]) == 5


def test_query_catalog_always_sends_an_empty_filter_and_a_very_large_limit():
    sent = []

    def runner(args, **kwargs):
        sent.append(json.loads(args[5]))
        out = json.dumps({"ok": True, "result": catalog_answer(photos(3), sent[-1])}) + "\n"
        return subprocess.CompletedProcess(args, 0, out.encode(), b"")

    found = query_catalog(runner, Path("cli"), Path("lib"), Path("."))
    assert CATALOG_LIMIT == 1_000_000 and sent == [{"filter": {}, "limit": 1_000_000}]
    assert [p["id"] for p in found] == [1, 2, 3]


@pytest.mark.parametrize("answer", [{"photos": photos(3), "total": 5}, {"photos": photos(3)}])
def test_a_total_that_is_not_the_number_of_photos_is_an_error(answer):
    """Never silently fewer photos (LC-R8): the answer says how many there are."""

    def runner(args, **kwargs):
        out = json.dumps({"ok": True, "result": answer}) + "\n"
        return subprocess.CompletedProcess(args, 0, out.encode(), b"")

    with pytest.raises(LightCraftFormatError, match=r"total|只返回了"):
        query_catalog(runner, Path("cli"), Path("lib"), Path("."))


def test_the_name_of_the_command_is_written_in_one_place():
    found = []
    # tools/export_fixtures.py records raw answers with the REA prototype, not with `lapse`: it
    # sends the same filter and limit but cannot use `lapse.lightcraft`
    recorders = {"export_fixtures.py"}
    for path in [*sorted((ROOT / "lapse").rglob("*.py")), *sorted((ROOT / "tools").rglob("*.py"))]:
        if path.name in recorders:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
        }
        found += [
            path.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and node.value == "catalog.query"
            and id(node) not in docs
        ]
    assert found == ["lightcraft.py"]  # `CATALOG_COMMAND`; every other call goes through it
    assert lightcraft.CATALOG_COMMAND == "catalog.query"


def test_the_recipes_list_a_library_through_query_catalog_and_fail_loudly_on_a_cut_answer():
    import importlib.util

    spec = importlib.util.spec_from_file_location("review", ROOT / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    sent = []

    def runner(answer):
        def run(args, **kwargs):
            sent.append(json.loads(args[5]))
            out = json.dumps({"ok": True, "result": answer}) + "\n"
            return subprocess.CompletedProcess(args, 0, out.encode(), b"")

        return run

    cut = {"photos": photos(200), "total": 523}
    with pytest.raises(LightCraftFormatError, match="只返回了"):
        review._lc_catalog(Path("lib"), Path("."), runner(cut))
    whole = {"photos": photos(523), "total": 523}
    assert len(review._lc_catalog(Path("lib"), Path("."), runner(whole))) == 523
    assert sent[-1] == {"filter": {}, "limit": 1_000_000}


@pytest.fixture
def many(tmp_path, monkeypatch):
    """A folder of 450 photos, so each of the two render libraries holds more than 200."""
    footage = tmp_path / "footage"
    footage.mkdir()
    count = 450
    for i in range(count):
        (footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    stand_in = Rig(footage)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
    monkeypatch.delenv("LAPSE_FFMPEG", raising=False)

    def run_with_stand_ins(options, **kwargs):
        stand_in.result = headless.run_headless(
            options,
            reader=stand_in.reader,
            decoder=stand_in.decoder,
            runner=stand_in,
            **kwargs,
        )
        return stand_in.result

    monkeypatch.setattr(entry, "run_headless", run_with_stand_ins)
    yield stand_in, count
    guard.reset()


def test_a_clip_of_more_than_400_frames_goes_through_step_5(many, tmp_path):
    stand_in, count = many
    assert listing(stand_in.footage)
    assert go(stand_in, tmp_path, "--range", f"0,{count - 1}", "--to", "5") == 0
    assert len(list((tmp_path / "proj" / "preview").glob("*.jpg"))) == count
    for state in stand_in.render_libraries.libraries.values():
        assert len(state["photos"]) > 200  # more than a default answer holds


def test_a_view_switched_to_picks_in_lightcraft_does_not_hide_the_grading(library, tmp_path):  # noqa: F811
    """The source the user chose in LightCraft survives in the library's `view.json`: a query
    without a filter then lists nothing and the read-back found no key frame at all."""
    assert go(library, tmp_path, "--range", f"0,{LAST}", "--to", "3") == 0
    grade(library, name(LAST), 2.0)
    library.stars[library.libraries["project"][name(LAST)][0]] = 4
    library.view = "picks"  # the user switched the source and closed LightCraft
    folder = tmp_path / "proj"
    assert go(library, tmp_path, "--to", "4", "--level", "0") == 0
    assert open_project(folder).project.keyframes[name(LAST)]["light"]["exposure"] == 2.0
    assert set(exposures(folder)) == {2.0}
    assert FIRST in library.result.keyframes_note  # the first frame was left out, not "none graded"
