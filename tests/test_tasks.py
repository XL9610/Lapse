"""UI-AC5 and WF-AC5: the background task layer checked with stand-in tasks (UI-R1b, WF-R6)."""

import threading
import time

import pytest

from lapse.tasks import QueueDispatcher, TaskScheduler, TaskState

TIMEOUT = 5
LANES = {"lapse-heavy", "lapse-preview"}


def lane_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name in LANES]


@pytest.fixture
def dispatcher() -> QueueDispatcher:
    return QueueDispatcher()


@pytest.fixture
def scheduler(dispatcher):
    sched = TaskScheduler(dispatcher)
    yield sched
    sched.shutdown()


def held(started: threading.Event, release: threading.Event, result=None):
    """A stand-in task that signals it started, then blocks until released."""

    def fn(data, ctx):
        started.set()
        assert release.wait(TIMEOUT)
        return data if result is None else result

    return fn


def test_snapshot_task_sees_inputs_as_submitted(scheduler, dispatcher):
    inputs = {"keyframes": [0, 100, 299], "level": {"strength": 1.0}}
    started, release = threading.Event(), threading.Event()
    committed = []
    handle = scheduler.submit_heavy(held(started, release), inputs, on_commit=committed.append)
    assert started.wait(TIMEOUT)
    inputs["keyframes"].append(400)
    inputs["level"]["strength"] = 0.5
    release.set()
    assert handle.wait(TIMEOUT)
    dispatcher.drain()
    assert committed == [{"keyframes": [0, 100, 299], "level": {"strength": 1.0}}]
    assert handle.state is TaskState.DONE


def test_version_bump_while_running_discards_result(scheduler, dispatcher):
    started, release = threading.Event(), threading.Event()
    committed = []
    handle = scheduler.submit_heavy(held(started, release, "old"), {}, on_commit=committed.append)
    assert started.wait(TIMEOUT)
    assert scheduler.bump_version() == 1
    release.set()
    assert handle.wait(TIMEOUT)
    dispatcher.drain()
    assert committed == []
    assert handle.state is TaskState.DISCARDED


def test_version_unchanged_commits_result(scheduler, dispatcher):
    started, release = threading.Event(), threading.Event()
    committed = []
    handle = scheduler.submit_heavy(held(started, release, "new"), {}, on_commit=committed.append)
    assert started.wait(TIMEOUT)
    release.set()
    assert handle.wait(TIMEOUT)
    dispatcher.drain()
    assert committed == ["new"]
    assert handle.state is TaskState.DONE
    assert scheduler.version == 0


def test_version_bump_after_return_before_drain_discards(scheduler, dispatcher):
    committed = []
    handle = scheduler.submit_heavy(lambda data, ctx: "late", {}, on_commit=committed.append)
    assert handle.wait(TIMEOUT)
    scheduler.bump_version()
    dispatcher.drain()
    assert committed == []
    assert handle.state is TaskState.DISCARDED


def test_dispatcher_commit_runs_on_draining_thread(scheduler, dispatcher):
    worker_ids, commit_ids, partial_ids = [], [], []

    def fn(data, ctx):
        worker_ids.append(threading.get_ident())
        ctx.publish("part")
        return "result"

    handle = scheduler.submit_heavy(
        fn,
        None,
        on_commit=lambda r: commit_ids.append(threading.get_ident()),
        on_partial=lambda p: partial_ids.append(threading.get_ident()),
    )
    assert handle.wait(TIMEOUT)
    assert commit_ids == [] and partial_ids == []
    assert handle.state is TaskState.RUNNING
    dispatcher.drain()
    main = threading.get_ident()
    assert commit_ids == [main] and partial_ids == [main]
    assert worker_ids != [main]
    assert handle.state is TaskState.DONE


def test_heavy_second_task_waits_for_first(scheduler, dispatcher):
    a_started, a_release = threading.Event(), threading.Event()
    b_started, b_release = threading.Event(), threading.Event()
    b_release.set()
    a = scheduler.submit_heavy(held(a_started, a_release, "a"), None)
    b = scheduler.submit_heavy(held(b_started, b_release, "b"), None)
    assert a_started.wait(TIMEOUT)
    assert not b_started.is_set()
    assert a.state is TaskState.RUNNING
    assert b.state is TaskState.WAITING
    a_release.set()
    assert b.wait(TIMEOUT)
    assert b_started.is_set()
    dispatcher.drain()
    assert a.state is TaskState.DONE and b.state is TaskState.DONE


def test_heavy_tasks_run_in_submission_order(scheduler, dispatcher):
    started, release = threading.Event(), threading.Event()
    order = []
    scheduler.submit_heavy(held(started, release), None)
    assert started.wait(TIMEOUT)
    handles = [scheduler.submit_heavy(lambda d, ctx: order.append(d), i) for i in range(5)]
    release.set()
    assert all(h.wait(TIMEOUT) for h in handles)
    assert order == [0, 1, 2, 3, 4]


def test_preview_runs_alongside_heavy(scheduler, dispatcher):
    h_started, h_release = threading.Event(), threading.Event()
    heavy = scheduler.submit_heavy(held(h_started, h_release), None)
    assert h_started.wait(TIMEOUT)
    preview = scheduler.submit_preview(lambda d, ctx: "p", None)
    assert preview.wait(TIMEOUT)
    assert heavy.state is TaskState.RUNNING
    h_release.set()
    assert heavy.wait(TIMEOUT)


def test_preview_only_newest_waiting_request_survives(scheduler, dispatcher):
    p0_started, p0_release = threading.Event(), threading.Event()
    starts = {i: threading.Event() for i in (1, 2, 3)}
    go = threading.Event()
    go.set()
    committed = []
    p0 = scheduler.submit_preview(held(p0_started, p0_release, "p0"), None, committed.append)
    assert p0_started.wait(TIMEOUT)
    p = {
        i: scheduler.submit_preview(held(starts[i], go, f"p{i}"), None, committed.append)
        for i in (1, 2, 3)
    }
    assert p[1].state is TaskState.DISCARDED
    assert p[2].state is TaskState.DISCARDED
    assert p[3].state is TaskState.WAITING
    p0_release.set()
    assert p[3].wait(TIMEOUT)
    dispatcher.drain()
    assert not starts[1].is_set() and not starts[2].is_set() and starts[3].is_set()
    assert committed == ["p0", "p3"]
    assert p0.state is TaskState.DONE
    assert p[3].state is TaskState.DONE


def test_preview_stale_result_discarded(scheduler, dispatcher):
    started, release = threading.Event(), threading.Event()
    committed = []
    handle = scheduler.submit_preview(held(started, release, "p"), None, committed.append)
    assert started.wait(TIMEOUT)
    scheduler.bump_version()
    release.set()
    assert handle.wait(TIMEOUT)
    dispatcher.drain()
    assert committed == []
    assert handle.state is TaskState.DISCARDED


def test_cancel_running_heavy_keeps_partials(scheduler, dispatcher):
    reached, resume = threading.Event(), threading.Event()
    partials, committed = [], []

    def fn(data, ctx):
        for i in range(10):
            if ctx.cancelled():
                return "stopped"
            ctx.publish(i)
            if i == 2:
                reached.set()
                assert resume.wait(TIMEOUT)
        return "all"

    handle = scheduler.submit_heavy(fn, None, committed.append, partials.append)
    assert reached.wait(TIMEOUT)
    handle.cancel()
    resume.set()
    assert handle.wait(TIMEOUT)
    dispatcher.drain()
    assert partials == [0, 1, 2]
    assert committed == []
    assert handle.state is TaskState.INCOMPLETE
    dispatcher.drain()
    assert partials == [0, 1, 2]


def test_cancel_running_heavy_that_raises_is_incomplete(scheduler, dispatcher):
    started, release = threading.Event(), threading.Event()

    def fn(data, ctx):
        started.set()
        assert release.wait(TIMEOUT)
        raise RuntimeError("interrupted")

    handle = scheduler.submit_heavy(fn, None)
    assert started.wait(TIMEOUT)
    handle.cancel()
    release.set()
    assert handle.wait(TIMEOUT)
    assert handle.state is TaskState.INCOMPLETE
    assert handle.error is None


def test_cancel_waiting_heavy_never_starts(scheduler, dispatcher):
    a_started, a_release = threading.Event(), threading.Event()
    b_started = threading.Event()
    committed = []
    a = scheduler.submit_heavy(held(a_started, a_release, "a"), None, committed.append)
    b = scheduler.submit_heavy(held(b_started, a_release, "b"), None, committed.append)
    assert a_started.wait(TIMEOUT)
    b.cancel()
    assert b.state is TaskState.INCOMPLETE
    assert b.wait(0)
    c = scheduler.submit_heavy(lambda d, ctx: "c", None, committed.append)
    a_release.set()
    assert c.wait(TIMEOUT)
    dispatcher.drain()
    assert not b_started.is_set()
    assert committed == ["a", "c"]
    assert a.state is TaskState.DONE
    assert b.state is TaskState.INCOMPLETE


def test_cancel_after_finish_has_no_effect(scheduler, dispatcher):
    committed = []
    handle = scheduler.submit_heavy(lambda d, ctx: "r", None, committed.append)
    assert handle.wait(TIMEOUT)
    handle.cancel()
    dispatcher.drain()
    assert committed == ["r"]
    assert handle.state is TaskState.DONE
    handle.cancel()
    assert handle.state is TaskState.DONE


def test_fail_keeps_exception_and_skips_commit(scheduler, dispatcher):
    committed = []
    error = ValueError("bad frame")

    def fn(data, ctx):
        raise error

    handle = scheduler.submit_heavy(fn, None, committed.append)
    assert handle.wait(TIMEOUT)
    dispatcher.drain()
    assert handle.state is TaskState.FAILED
    assert handle.error is error
    assert committed == []


def test_shutdown_waiting_tasks_never_start(dispatcher):
    sched = TaskScheduler(dispatcher)
    started, release = threading.Event(), threading.Event()
    b_started = threading.Event()
    a = sched.submit_heavy(held(started, release), None)
    b = sched.submit_heavy(held(b_started, release), None)
    assert started.wait(TIMEOUT)
    stopper = threading.Thread(target=sched.shutdown)
    stopper.start()
    assert b.wait(TIMEOUT)
    release.set()
    stopper.join(TIMEOUT)
    assert not stopper.is_alive()
    assert a.wait(0)
    assert not b_started.is_set()
    assert b.state is TaskState.INCOMPLETE
    with pytest.raises(RuntimeError):
        sched.submit_preview(lambda d, ctx: None, None)


def test_shutdown_ends_both_lane_threads_even_with_a_running_heavy_task():
    scheduler = TaskScheduler(QueueDispatcher())
    assert {t.name for t in lane_threads()} >= LANES
    own = [t for t in lane_threads()]
    started, release = threading.Event(), threading.Event()
    scheduler.submit_heavy(held(started, release), {})
    assert started.wait(TIMEOUT)
    threading.Timer(0.2, release.set).start()
    scheduler.shutdown()
    assert all(not t.is_alive() for t in own)
    scheduler.shutdown()  # repeating is harmless


def test_a_result_finishing_after_shutdown_is_dropped_and_submitting_raises():
    dispatcher = QueueDispatcher()
    scheduler = TaskScheduler(dispatcher)
    started, release = threading.Event(), threading.Event()
    committed, partials = [], []

    def fn(data, ctx):
        started.set()
        assert release.wait(TIMEOUT)
        ctx.publish("late")
        return "late"

    handle = scheduler.submit_preview(
        fn, {}, on_commit=committed.append, on_partial=partials.append
    )
    assert started.wait(TIMEOUT)
    scheduler.shutdown(timeout=0.1)
    dispatcher.close()
    release.set()
    assert handle.wait(TIMEOUT)
    dispatcher.drain()
    assert committed == [] and partials == []
    with pytest.raises(RuntimeError):
        scheduler.submit_heavy(lambda data, ctx: None, {})
    with pytest.raises(RuntimeError):
        scheduler.submit_preview(lambda data, ctx: None, {})


def test_a_commit_posted_before_shutdown_does_not_run_after_it():
    dispatcher = QueueDispatcher()
    scheduler = TaskScheduler(dispatcher)
    committed = []
    handle = scheduler.submit_preview(lambda data, ctx: 1, {}, on_commit=committed.append)
    assert handle.wait(TIMEOUT)
    scheduler.shutdown()
    dispatcher.drain()
    assert committed == []


def test_shutdown_is_bounded_by_its_timeout_and_the_thread_ends_once_released():
    scheduler = TaskScheduler(QueueDispatcher())
    started, release = threading.Event(), threading.Event()
    preview = [t for t in lane_threads() if t.name == "lapse-preview"][-1]
    scheduler.submit_preview(held(started, release), {})
    assert started.wait(TIMEOUT)
    begin = time.monotonic()
    scheduler.shutdown(timeout=0.5)
    elapsed = time.monotonic() - begin
    assert 0.4 <= elapsed < 2.5
    assert preview.is_alive()
    release.set()
    preview.join(TIMEOUT)
    assert not preview.is_alive()
