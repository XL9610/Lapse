"""UI-AC23 (UI-R24): the trim lines and grips of the curve screen, the keys I and O, step 1's In and
Out parameters with 用当前帧, and the new keys and texts inside their boxes in both languages. Run
with `--gui`. The state-building helpers are executed by `tests/test_ui_range.py` too."""

import hashlib
from pathlib import Path

import pytest

from lapse import i18n
from lapse.ui_session import BROWSE_ONLY_REASON
from tests.test_i18n_gui import CUT
from tests.test_ui_shell import (
    CONFIGURED,
    TOOLS,
    build_state,
    evaluate,
    js_json,
    open_window,
    pointer,
    project,
    push,
    release_windows,
    viewport_or_skip,
    wait,
    write_photo,
)

pytestmark = pytest.mark.gui

COUNT = 60
CLIP = (10, 49)


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    release_windows()


@pytest.fixture(params=["zh", "en"])
def language(request):
    i18n.set_language(request.param)
    return request.param


def edit_state(
    clip=(17, 1061),
    suggested=(17, 1061),
    *,
    can_edit=True,
    reason=None,
    chosen=True,
    count=1062,
    frame=30,
    keys=(),
) -> dict:
    """A state with step 1 done: the page selects step 1 (its display holds the range line, In and
    Out, and the keys 保留全部 / 用当前帧 / - / +)."""
    from datetime import datetime, timedelta

    from lapse.ui_state import TableBase, build_scope, build_table

    p = project(1)
    p.clip_range = clip
    p.range_chosen = chosen
    p.keyframes = {f"DSC{i:05d}": {} for i in keys}
    start = datetime(2026, 1, 1, 10, 0, 0)
    base = TableBase(
        list(range(count)),
        [f"DSC{i:05d}" for i in range(count)],
        [start + timedelta(seconds=30 * i) for i in range(count)],
        [0.01] * count,
        [8.0] * count,
        [100.0] * count,
        [i / 20 for i in range(count)],
        [0.1] * count,
        [i in keys for i in range(count)],
        [[] for _ in range(count)],
        [clip[0] <= i <= clip[1] for i in range(count)],
    )
    return build_state(
        p,
        CONFIGURED,
        name="p",
        frame_count=count,
        frame=frame,
        keyframe_frames=list(keys),
        table=build_table(base),
        scope=build_scope(p, base),
        range_edit={"can_edit": can_edit, "reason": reason},
        suggested=suggested,
        detection=(1, 12),
        **TOOLS,
    )


def prepare_folder(tmp_path, count=COUNT, clip=CLIP, *, chosen=True, gap_at=None) -> Path:
    """A folder with `count` photos, a frames table and a project whose step 1 is done and whose
    clip range is ``clip`` (no Qt); the project folder."""
    from lapse import guard
    from lapse.project import create, save

    footage = tmp_path / "footage"
    footage.mkdir()
    project_dir = footage / ".lapse"
    guard.init([footage])
    created = create(project_dir, footage)
    created.workflow.complete(1)
    created.clip_range, created.range_chosen = clip, chosen
    save(project_dir, created)
    browse = project_dir / "cache" / "browse"
    browse.mkdir(parents=True, exist_ok=True)
    lines = ["index,file,capture_time,shutter_s,aperture,iso,program,model,lum_ev"]
    for n in range(count):
        (footage / f"F{n}.ARW").write_bytes(b"")
        write_photo(browse / f"F{n}.jpg", (300, 200), (n * 4 % 256, 80, 120))
        seconds = n + (300 if gap_at is not None and n >= gap_at else 0)  # a pause: a suggestion
        stamp = f"2026-01-01T10:{seconds // 60:02d}:{seconds % 60:02d}.000"
        lines.append(f"{n},F{n}.ARW,{stamp},0.01,8.0,100,,,{-0.5 + n / 100}")
    (project_dir / "cache" / "frames.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return project_dir


def range_window(tmp_path, size=(1600, 1000), **folder):
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow
    from tests.test_ui_shell import OPENED

    project_dir = prepare_folder(tmp_path, **folder)
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    OPENED.append(window)
    window.setMinimumSize(0, 0)
    window.resize(*size)
    assert window.session.open_dir(project_dir)
    window.refresh()
    window.show()
    import time

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if evaluate(app, window, "document.querySelectorAll('[data-step]').length") == 7:
            break
        wait(app, 0.2)
    wait(app, 0.5)
    select_step_1(app, window)
    return app, window, project_dir


def select_step_1(app, window) -> None:
    evaluate(app, window, "document.querySelector('[data-step=\"1\"]').click()")
    wait(app, 0.3)


def stored_bytes(project_dir: Path) -> bytes:
    return (project_dir / "project.json").read_bytes()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# the boxes of the scope's plot, the trim lines and grips, and what the page shows of the range
RANGE_INFO = """(() => {
  const q = (s) => document.querySelector(s);
  const box = (s) => {
    const e = q(s);
    if (e === null) return null;
    const r = e.getBoundingClientRect();
    return {l: r.left, t: r.top, w: r.width, h: r.height};
  };
  const scale = Number(q('[data-panel]').dataset.scale);
  const hatch = q('[data-hatch=left]');
  const text = q('[data-range]');
  const meta = q('.topbar .meta');
  const params = Array.from(document.querySelectorAll('[data-param]'))
    .map((e) => e.textContent.trim());
  return {
    scale, plot: box('[data-plot]'), gripIn: box('[data-grip=in]'), gripOut: box('[data-grip=out]'),
    lineIn: box('[data-trim=in]'), lineOut: box('[data-trim=out]'),
    hatch: hatch === null ? 0 : hatch.getBoundingClientRect().width,
    range: text === null ? null : text.textContent,
    strip: q('.strip .text').textContent,
    tip: text === null ? null : text.getAttribute('data-tip'),
    caption: meta === null ? null : meta.textContent,
    params, grips: document.querySelectorAll('[data-grip]').length,
    current: (q('.lrow[data-current=true]') || {dataset: {}}).dataset.frame,
  };
})()"""


def info(app, window) -> dict:
    return js_json(app, window, RANGE_INFO)


def plot_x(geometry: dict, frame: int) -> float:
    plot = geometry["plot"]
    return plot["l"] + plot["w"] * frame / (COUNT - 1)


def plot_y(geometry: dict) -> float:
    plot = geometry["plot"]
    return plot["t"] + plot["h"] / 2


def center(box: dict) -> tuple[float, float]:
    return box["l"] + box["w"] / 2, box["t"] + box["h"] / 2


def spy_on_saves(window) -> list:
    """Record each `set_clip_ends` the page sends (the one save of a drag)."""
    calls: list = []
    real = window.set_clip_ends

    def spy(first, last):
        calls.append((first, last))
        real(first, last)

    window.set_clip_ends = spy
    return calls


def press_key(window, which, modifier=None) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    target = window.view.focusProxy() or window.view
    QTest.keyClick(target, which, modifier or Qt.KeyboardModifier.NoModifier)


def test_dragging_the_in_grip_changes_the_page_and_saves_once_on_release(tmp_path):
    app, window, project_dir = range_window(tmp_path)
    calls = spy_on_saves(window)
    before = stored_bytes(project_dir)
    start = info(app, window)
    assert start["range"].startswith("40 帧 · 成片")
    assert start["caption"] == "40 帧 · 剪辑 0010–0049 · 10:00–10:00"
    x, y = center(start["gripIn"])
    pointer(app, window, "press", x, y)
    x, y = plot_x(start, 25), plot_y(start)
    pointer(app, window, "move", x, y)
    during = info(app, window)
    assert during["range"].startswith("25 帧 · 成片")
    assert during["caption"] == "25 帧 · 剪辑 0025–0049 · 10:00–10:00"
    assert during["params"][0].endswith("0025")
    assert during["hatch"] == pytest.approx(start["plot"]["w"] * 25 / (COUNT - 1), abs=1.5)
    assert during["current"] == "25"  # the monitor follows the dragged end
    assert stored_bytes(project_dir) == before and calls == []
    pointer(app, window, "release", x, y)
    wait(app, 0.6)
    assert calls == [(25, 49)]
    assert digest(stored_bytes(project_dir)) != digest(before)
    after = info(app, window)
    assert after["range"].startswith("25 帧 · 成片")
    assert window.session.project.clip_range == (25, 49)
    window.close()


def test_the_dragged_end_stops_at_the_limits(tmp_path):
    app, window, project_dir = range_window(tmp_path)
    calls = spy_on_saves(window)
    start = info(app, window)
    x, y = center(start["gripIn"])
    pointer(app, window, "press", x, y)
    x, y = plot_x(start, 58), plot_y(start)  # past the out-point
    pointer(app, window, "move", x, y)
    assert info(app, window)["range"].startswith("2 帧 · 成片")
    pointer(app, window, "release", x, y)
    wait(app, 0.6)
    assert calls == [(48, 49)] and window.session.project.clip_range == (48, 49)
    window.close()


def test_a_press_9_px_away_from_the_line_still_changes_the_frame(tmp_path):
    app, window, project_dir = range_window(tmp_path)
    calls = spy_on_saves(window)
    window.session.set_frame(30)
    wait(app, 0.3)
    before = stored_bytes(project_dir)
    start = info(app, window)
    line = start["lineIn"]["l"] + start["lineIn"]["w"] / 2
    x, y = line + 9 * start["scale"] + 1, plot_y(start)
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    wait(app, 0.4)
    near = round((x - start["plot"]["l"]) / start["plot"]["w"] * (COUNT - 1))
    assert near != 30 and info(app, window)["current"] == str(near)
    assert calls == [] and stored_bytes(project_dir) == before
    assert info(app, window)["range"].startswith("40 帧 · 成片")
    window.close()


def test_escape_during_a_drag_restores_the_range_and_the_frame(tmp_path):
    from PySide6.QtCore import Qt

    app, window, project_dir = range_window(tmp_path)
    calls = spy_on_saves(window)
    window.session.set_frame(30)
    wait(app, 0.3)
    before = stored_bytes(project_dir)
    start = info(app, window)
    x, y = center(start["gripOut"])
    pointer(app, window, "press", x, y)
    x, y = plot_x(start, 35), plot_y(start)
    pointer(app, window, "move", x, y)
    assert info(app, window)["range"].startswith("26 帧 · 成片")
    press_key(window, Qt.Key.Key_Escape)
    wait(app, 0.4)
    after = info(app, window)
    assert after["range"].startswith("40 帧 · 成片")
    assert after["caption"] == "40 帧 · 剪辑 0010–0049 · 10:00–10:00"
    pointer(app, window, "release", x, y)
    wait(app, 0.6)
    assert calls == [] and stored_bytes(project_dir) == before
    assert info(app, window)["current"] == "30" and window.session.frame == 30
    window.close()


def test_a_system_interruption_of_a_drag_drops_it_without_saving(tmp_path):
    app, window, project_dir = range_window(tmp_path)
    calls = spy_on_saves(window)
    window.session.set_frame(30)
    wait(app, 0.3)
    before = stored_bytes(project_dir)
    start = info(app, window)
    x, y = center(start["gripIn"])
    pointer(app, window, "press", x, y)
    x, y = plot_x(start, 25), plot_y(start)
    pointer(app, window, "move", x, y)
    assert info(app, window)["range"].startswith("25 帧 · 成片")
    evaluate(
        app,
        window,
        "document.querySelector('[data-seek]').dispatchEvent("
        "new PointerEvent('pointercancel', {bubbles: true, pointerId: 1}))",
    )
    wait(app, 0.4)
    after = info(app, window)
    assert after["range"].startswith("40 帧 · 成片")
    assert after["caption"] == "40 帧 · 剪辑 0010–0049 · 10:00–10:00"
    pointer(app, window, "release", x, y)
    wait(app, 0.6)
    assert calls == [] and stored_bytes(project_dir) == before
    assert window.session.frame == 30
    window.close()


PENDING = {"clip": (0, COUNT - 1), "chosen": False, "gap_at": 10}  # the suggestion is 10-59


def test_while_the_suggestion_is_pending_the_display_keeps_the_scan_text(tmp_path):
    app, window, project_dir = range_window(tmp_path, **PENDING)
    calls = spy_on_saves(window)
    got = info(app, window)
    assert got["range"] is None and got["strip"].startswith("断档 1 处")
    assert got["params"] == ["入点 0000", "出点 0059"]
    assert evaluate(app, window, "document.querySelector('[data-choice]') !== null")
    before = stored_bytes(project_dir)
    x, y = center(got["gripIn"])
    pointer(app, window, "press", x, y)
    x, y = plot_x(got, 5), plot_y(got)
    pointer(app, window, "move", x, y)
    during = info(app, window)
    assert during["strip"].startswith("断档 1 处")  # the scan text stays; the parameter follows
    assert during["params"] == ["入点 0005", "出点 0059"]
    assert during["caption"] == "55 帧 · 剪辑 0005–0059 · 10:00–10:05"
    assert stored_bytes(project_dir) == before and calls == []
    pointer(app, window, "release", x, y)
    wait(app, 0.6)
    assert calls == [(5, 59)]
    assert info(app, window)["range"].startswith("55 帧 · 成片")  # chosen now
    window.close()


def test_the_range_line_comes_once_the_range_is_chosen(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    app, window, project_dir = range_window(tmp_path / "a", **PENDING)
    click(app, window, "[data-execute]")  # 采用建议范围
    assert window.session.project.clip_range == (10, 59)
    assert info(app, window)["range"].startswith("50 帧 · 成片")
    window.close()
    release_windows()
    app, window, project_dir = range_window(tmp_path / "b", **PENDING)
    click(app, window, "[data-choice]")  # 保留全部
    assert (
        window.session.project.clip_range == (0, COUNT - 1) and window.session.project.range_chosen
    )
    got = info(app, window)
    assert got["range"].startswith("60 帧 · 成片") and len(got["params"]) == 2
    window.close()


def test_the_keys_i_and_o_set_the_ends_to_the_current_frame(tmp_path):
    from PySide6.QtCore import Qt

    app, window, project_dir = range_window(tmp_path)
    window.session.set_frame(20)
    wait(app, 0.3)
    press_key(window, Qt.Key.Key_I)
    wait(app, 0.4)
    assert window.session.project.clip_range == (20, 49)
    window.session.set_frame(40)
    wait(app, 0.3)
    press_key(window, Qt.Key.Key_O, Qt.KeyboardModifier.ShiftModifier)
    wait(app, 0.4)
    assert window.session.project.clip_range == (20, 40)
    window.session.set_frame(45)  # beyond the out-point: nothing changes
    wait(app, 0.3)
    before = stored_bytes(project_dir)
    press_key(window, Qt.Key.Key_I)
    wait(app, 0.4)
    assert window.session.project.clip_range == (20, 40) and stored_bytes(project_dir) == before
    assert "入点不能在出点之后" in window.session.notice["text"]
    window.close()


def click(app, window, selector: str) -> None:
    evaluate(app, window, f"document.querySelector('{selector}').click()")
    wait(app, 0.4)


def test_minus_plus_and_use_current_frame_move_the_highlighted_end(tmp_path):
    app, window, project_dir = range_window(tmp_path)
    click(app, window, '[data-adjust="plus"]')  # the in-point is highlighted at first
    assert window.session.project.clip_range == (11, 49)
    click(app, window, '[data-param="range_out"]')
    click(app, window, '[data-adjust="minus"]')
    assert window.session.project.clip_range == (11, 48)
    window.session.set_frame(30)
    wait(app, 0.3)
    click(app, window, '[data-param="range_in"]')
    click(app, window, "[data-use-current]")
    assert window.session.project.clip_range == (30, 48)
    window.session.set_frame(40)
    wait(app, 0.3)
    click(app, window, '[data-param="range_out"]')
    click(app, window, "[data-use-current]")
    assert window.session.project.clip_range == (30, 40)
    window.close()


def test_nothing_can_be_set_while_a_task_runs_or_the_folder_is_browse_only(tmp_path):
    from PySide6.QtCore import Qt

    app, window, project_dir = range_window(tmp_path)
    session = window.session
    session.running = 5
    window.refresh()
    wait(app, 0.4)
    got = info(app, window)
    assert got["grips"] == 0 and got["params"] == []
    assert "正在运行" in got["tip"]
    session.set_frame(20)
    wait(app, 0.3)
    press_key(window, Qt.Key.Key_I)
    wait(app, 0.3)
    assert session.project.clip_range == CLIP
    session.running = None
    session.browse_only = True
    window.refresh()
    wait(app, 0.4)
    got = info(app, window)
    assert got["grips"] == 0 and got["params"] == [] and BROWSE_ONLY_REASON in got["tip"]
    press_key(window, Qt.Key.Key_O)
    wait(app, 0.3)
    assert session.project.clip_range == CLIP
    session.browse_only = False
    session.project.workflow.reset_to_available(1)
    window.refresh()
    wait(app, 0.4)
    got = info(app, window)
    assert got["grips"] == 0 and got["params"] == []
    press_key(window, Qt.Key.Key_I)
    wait(app, 0.3)
    assert session.project.clip_range == CLIP
    window.close()


# The new keys and texts against their boxes (I18N-R7): the range line on one line, whole and clear
# of the title and the parameters, the parameters at the right end under it; the keys beside the
# display with their text inside; the hints inside the footer; the grips 16 x 16 px or more.
LAYOUT = """(() => {
  /*CUT*/
  const out = [];
  const q = (s) => document.querySelector(s);
  const all = (s) => Array.from(document.querySelectorAll(s));
  const box = (e) => e.getBoundingClientRect();
  const textBox = (e) => {
    const range = document.createRange();
    range.selectNodeContents(e);
    return range;
  };
  const meet = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5
    && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const inside = (a, b) => a.left >= b.left - 0.5 && a.right <= b.right + 0.5
    && a.top >= b.top - 0.5 && a.bottom <= b.bottom + 0.5;
  const strip = q('.strip');
  const text = strip.querySelector('.text');
  const stacked = strip.querySelector('[data-range]') === null;  // pending: the scan text
  if (text === null) return ['no text'];
  const range = textBox(text);
  const mine = range.getBoundingClientRect();
  const lines = new Set(Array.from(range.getClientRects()).map((r) => Math.round(r.top))).size;
  if (lines > (stacked ? 2 : 1)) out.push('text on too many lines: ' + text.textContent);
  if (stacked && mine.height > 32.5) out.push('scan text over two lines: ' + text.textContent);
  if (cut(text)) out.push('range line cut off: ' + text.textContent);
  if (!inside(mine, box(strip))) out.push('range line outside the display');
  const title = strip.querySelector('.title');
  if (meet(mine, box(title))) out.push('range line meets the title');
  const fields = Array.from(strip.querySelectorAll('.fld'));
  if (fields.length !== 2) out.push('parameters: ' + fields.length);
  fields.forEach((f) => {
    const r = box(f);
    if (r.top - box(strip).top < 3 - 0.01 || box(strip).bottom - r.bottom < 3 - 0.01) {
      out.push('parameter closer than 3 px to the display edge: ' + f.textContent);
    }
    const t = textBox(f).getBoundingClientRect();
    if (!inside(t, r)) out.push('parameter text outside its key: ' + f.textContent);
    if (!inside(r, box(strip))) out.push('parameter outside the display: ' + f.textContent);
    if (meet(r, mine)) out.push('parameter meets the range line: ' + f.textContent);
    fields.forEach((g) => {
      if (f !== g && meet(r, box(g))) out.push('parameters meet');
    });
  });
  if (fields.length === 2) {
    const scale = box(strip).width / strip.offsetWidth;
    const end = box(strip).right - scale * parseFloat(getComputedStyle(strip).paddingRight);
    if (Math.abs(box(fields[1]).right - end) > 1) out.push('parameters not at the right end');
  }
  const keys = all('.stripline .adjust');
  keys.forEach((k) => {
    const t = textBox(k).getBoundingClientRect();
    if (!inside(t, box(k))) out.push('key text outside its key: ' + k.textContent);
    if (cut(k)) out.push('key text cut off: ' + k.textContent);
    if (meet(box(k), box(strip))) out.push('key meets the display: ' + k.textContent);
    keys.forEach((o) => {
      if (k !== o && meet(box(k), box(o))) out.push('keys meet: ' + k.textContent);
    });
  });
  const line = q('.stripline').getBoundingClientRect();
  keys.forEach((k) => {
    if (box(k).right > line.right + 0.5) out.push('key outside the row: ' + k.textContent);
  });
  const footer = q('.footer');
  const hints = Array.from(footer.querySelectorAll(':scope > .lbl'));
  hints.forEach((h) => {
    if (!inside(textBox(h).getBoundingClientRect(), box(footer))) {
      out.push('hint outside the footer: ' + h.textContent);
    }
    hints.forEach((o) => {
      if (h !== o && meet(box(h), box(o))) out.push('hints meet: ' + h.textContent);
    });
  });
  const scale = Number(q('[data-panel]').dataset.scale);
  all('[data-grip]').forEach((g) => {
    const r = box(g);
    if (r.width / scale < 15.99 || r.height / scale < 15.99) out.push('grip under 16 px');
  });
  if (all('[data-trim]').length !== 2) out.push('trim lines: ' + all('[data-trim]').length);
  all('[data-trim]').forEach((l) => {
    if (getComputedStyle(l).backgroundColor !== 'rgb(185, 240, 201)') {
      out.push('trim line colour ' + getComputedStyle(l).backgroundColor);
    }
  });
  return out;
})()""".replace("/*CUT*/", CUT)

# the in and out ends of the widest texts: four-digit numbers, the longest count and film length
LAYOUT_STATES = {
    "suggested and chosen": dict(clip=(17, 1061), suggested=(17, 1061)),
    "cut by hand (keep all and back to suggested)": dict(clip=(100, 900), suggested=(17, 1061)),
    "pending choice": dict(clip=(0, 1061), suggested=(17, 1061), chosen=False),
    "all frames suggested, cut": dict(clip=(100, 900), suggested=(0, 1061)),
    "hollow key frames": dict(clip=(100, 900), suggested=(17, 1061), keys=(5, 500, 1000)),
}


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_the_new_keys_and_texts_lie_inside_their_boxes(language, size):
    app, window = open_window(edit_state(), size)
    viewport_or_skip(app, window, size)
    bad = []
    for label, kwargs in LAYOUT_STATES.items():
        push(app, window, edit_state(**kwargs))
        select_step_1(app, window)
        bad += [f"{label}: {found}" for found in js_json(app, window, LAYOUT)]
    window.close()
    assert bad == []


FIELDS = (
    "Array.from(document.querySelectorAll('.strip .fld')).map(e => { const r ="
    " e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })"
)


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_in_and_out_do_not_move_when_the_suggestion_is_decided(language, size):
    app, window = open_window(edit_state(chosen=False, clip=(17, 1061), suggested=(30, 1061)), size)
    viewport_or_skip(app, window, size)
    select_step_1(app, window)
    pending = js_json(app, window, FIELDS)
    assert len(pending) == 2 and js_json(
        app, window, "document.querySelector('[data-range]') === null"
    )
    push(app, window, edit_state(chosen=True, clip=(17, 1061), suggested=(30, 1061)))
    select_step_1(app, window)
    decided = js_json(app, window, FIELDS)
    assert js_json(app, window, "document.querySelector('[data-range]') !== null")
    window.close()
    assert decided == pending


def test_a_key_frame_outside_the_range_is_drawn_hollow_and_dim():
    # 14 frames, so every log row is drawn: frame 2 is a key frame outside the range, 9 inside
    state = edit_state(clip=(5, 13), suggested=(5, 13), count=14, frame=7, keys=(2, 9))
    app, window = open_window(state, (1600, 1000))
    marks = js_json(
        app,
        window,
        "Array.from(document.querySelectorAll('[data-keyframe]')).map(e => ({frame:"
        " Number(e.dataset.keyframe), outside: e.dataset.outside,"
        " fill: getComputedStyle(e.querySelector('span')).backgroundColor,"
        " opacity: getComputedStyle(e.querySelector('span')).opacity}))",
    )
    assert marks == [
        {"frame": 2, "outside": "true", "fill": "rgba(0, 0, 0, 0)", "opacity": "0.45"},
        {"frame": 9, "outside": "false", "fill": "rgb(230, 255, 238)", "opacity": "1"},
    ]
    cells = js_json(
        app,
        window,
        "['2', '9'].map(f => {"
        " const row = document.querySelector('.lrow[data-frame=\"' + f + '\"]');"
        " return row === null ? null : row.querySelector('[data-col=key]').textContent; })",
    )
    assert cells == ["◇", "◆"]  # the record screen too (UI-R24 item 6)
    window.close()
