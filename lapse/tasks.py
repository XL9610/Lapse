"""The background task layer (UI-R1b) and its two lanes (WF-R6). Standard library only, no Qt.

A task takes a deep-copy snapshot of its inputs at submission, runs on a lane's worker thread and
hands its result to a dispatcher, which runs the commit step on the UI thread. The commit step
compares the version recorded at submission with the scheduler's global version at that moment
and drops stale results. The heavy lane runs one task at a time in submission order; the preview
lane keeps only the newest waiting request. Cancelling keeps the partial results already
published and ends the task 未完成.
"""

import copy
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from enum import Enum
from typing import Any, Protocol

type TaskFn = Callable[[Any, TaskContext], Any]
type Callback = Callable[[Any], None]

SHUTDOWN_TIMEOUT = 10.0  # seconds `TaskScheduler.shutdown` waits in all for its two lanes to end


class TaskState(Enum):
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    INCOMPLETE = "incomplete"
    DISCARDED = "discarded"
    FAILED = "failed"


class Dispatcher(Protocol):
    """Runs posted callables on the UI thread."""

    def post(self, fn: Callable[[], None]) -> None: ...


class QueueDispatcher:
    """`post` is thread-safe; `drain` runs every queued callable on the calling thread, in order.
    After `close` posts are dropped and `drain` runs nothing."""

    def __init__(self) -> None:
        self._queue: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._closed = False

    def post(self, fn: Callable[[], None]) -> None:
        if not self._closed:
            self._queue.put(fn)

    def close(self) -> None:
        self._closed = True

    def drain(self) -> None:
        while not self._closed:
            try:
                fn = self._queue.get_nowait()
            except queue.Empty:
                return
            fn()


class TaskContext:
    """What a running task sees besides its snapshot: the cancel flag and the partial outlet."""

    def __init__(self, handle: "TaskHandle", dispatcher: Dispatcher, on_partial: Callback | None):
        self._handle = handle
        self._dispatcher = dispatcher
        self._on_partial = on_partial

    def cancelled(self) -> bool:
        return self._handle._cancel_requested

    def publish(self, partial: Any) -> None:
        """Deliver one partial result through the dispatcher; it is kept whatever happens next."""
        if self._on_partial is not None:
            on_partial = self._on_partial
            self._dispatcher.post(lambda: on_partial(partial))


class TaskHandle:
    def __init__(
        self,
        fn: TaskFn,
        snapshot: Any,
        version: int,
        dispatcher: Dispatcher,
        on_commit: Callback | None,
        on_partial: Callback | None,
    ):
        self._fn = fn
        self._snapshot = snapshot
        self._on_commit = on_commit
        self.version = version
        self.error: BaseException | None = None
        self._state = TaskState.WAITING
        self._lock = threading.Lock()
        self._cancel_requested = False
        self._finished = False
        self._ended = threading.Event()
        self._context = TaskContext(self, dispatcher, on_partial)

    @property
    def state(self) -> TaskState:
        return self._state

    def cancel(self) -> None:
        """Request cancellation (WF-R6). No effect once the task function has returned."""
        with self._lock:
            if self._finished:
                return
            self._cancel_requested = True
            if self._state is TaskState.WAITING:
                self._end(TaskState.INCOMPLETE)

    def wait(self, timeout: float | None = None) -> bool:
        """Whether the task left its worker within `timeout`: it has a final state, or it returned
        a result and its commit step has been posted to the dispatcher."""
        return self._ended.wait(timeout)

    def _end(self, state: TaskState) -> None:
        # Caller holds self._lock.
        self._state = state
        self._finished = True
        self._ended.set()

    def _drop(self, state: TaskState) -> None:
        """End a task that never started; no effect if it is not waiting any more."""
        with self._lock:
            if self._state is TaskState.WAITING:
                self._end(state)


class _Lane:
    """One worker thread over a FIFO of waiting tasks; with `latest_only`, at most one waits."""

    def __init__(self, name: str, latest_only: bool, run: Callable[[TaskHandle], None]):
        self._latest_only = latest_only
        self._run: Callable[[TaskHandle], None] | None = run
        self._cond = threading.Condition()
        self._waiting: deque[TaskHandle] = deque()
        self._stopping = False
        self._thread = threading.Thread(target=self._loop, name=name, daemon=True)
        self._thread.start()

    def put(self, handle: TaskHandle) -> None:
        with self._cond:
            if self._stopping:
                raise RuntimeError("scheduler is shut down")
            if self._latest_only:
                while self._waiting:
                    self._waiting.popleft()._drop(TaskState.DISCARDED)
            self._waiting.append(handle)
            self._cond.notify()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._waiting and not self._stopping:
                    self._cond.wait()
                if self._stopping:
                    return
                handle = self._waiting.popleft()
            self._run(handle)

    def stop(self) -> None:
        """Stop taking tasks: waiting ones never start and end 未完成; the worker leaves after the
        task it is running."""
        with self._cond:
            self._stopping = True
            pending = list(self._waiting)
            self._waiting.clear()
            self._cond.notify()
        for handle in pending:
            handle._drop(TaskState.INCOMPLETE)

    def join(self, deadline: float) -> None:
        """Wait for the worker until the `time.monotonic()` ``deadline``; a worker still running a
        task then stays a daemon thread."""
        self._thread.join(max(0.0, deadline - time.monotonic()))
        if not self._thread.is_alive():
            self._run = None  # break the scheduler <-> lane cycle, so no collector frees Qt objects


class TaskScheduler:
    """The global version plus the heavy and preview lanes (WF-R6)."""

    def __init__(self, dispatcher: Dispatcher):
        self._dispatcher = dispatcher
        self._lock = threading.Lock()
        self._version = 0
        self._shut = False
        self._heavy = _Lane("lapse-heavy", latest_only=False, run=self._run)
        self._preview = _Lane("lapse-preview", latest_only=True, run=self._run)

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    def bump_version(self) -> int:
        """Call whenever the inputs change; results of tasks submitted before become stale."""
        with self._lock:
            self._version += 1
            return self._version

    def submit_heavy(
        self,
        fn: TaskFn,
        inputs: Any,
        on_commit: Callback | None = None,
        on_partial: Callback | None = None,
    ) -> TaskHandle:
        return self._submit(self._heavy, fn, inputs, on_commit, on_partial)

    def submit_preview(
        self,
        fn: TaskFn,
        inputs: Any,
        on_commit: Callback | None = None,
        on_partial: Callback | None = None,
    ) -> TaskHandle:
        return self._submit(self._preview, fn, inputs, on_commit, on_partial)

    def shutdown(self, timeout: float = SHUTDOWN_TIMEOUT) -> None:
        """Stop both workers and join them for at most ``timeout`` seconds in all. Waiting tasks
        never start and end 未完成; a running task is not interrupted, a worker still busy at the
        deadline is left as a daemon thread, and the result of any task is dropped. Safe to
        repeat."""
        self._shut = True
        deadline = time.monotonic() + timeout
        self._heavy.stop()
        self._preview.stop()
        self._heavy.join(deadline)
        self._preview.join(deadline)

    def _submit(
        self,
        lane: _Lane,
        fn: TaskFn,
        inputs: Any,
        on_commit: Callback | None,
        on_partial: Callback | None,
    ) -> TaskHandle:
        snapshot = copy.deepcopy(inputs)
        handle = TaskHandle(fn, snapshot, self.version, self._dispatcher, on_commit, on_partial)
        lane.put(handle)
        return handle

    def _run(self, handle: TaskHandle) -> None:
        with handle._lock:
            if handle._state is not TaskState.WAITING:
                return
            handle._state = TaskState.RUNNING
        result = error = None
        try:
            result = handle._fn(handle._snapshot, handle._context)
        except Exception as exc:
            error = exc
        with handle._lock:
            if handle._cancel_requested:
                handle._end(TaskState.INCOMPLETE)
                return
            if error is not None:
                handle.error = error
                handle._end(TaskState.FAILED)
                return
            handle._finished = True
        self._dispatcher.post(lambda: self._commit(handle, result))
        handle._ended.set()

    def _commit(self, handle: TaskHandle, result: Any) -> None:
        """Runs on the dispatcher's thread: commit only if no input changed since submission and
        the scheduler is not shut down."""
        if self._shut:
            handle._state = TaskState.DISCARDED
            return
        with handle._lock:
            current = handle.version == self.version
            handle._state = TaskState.DONE if current else TaskState.DISCARDED
        if current and handle._on_commit is not None:
            handle._on_commit(result)
