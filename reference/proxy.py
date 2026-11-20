"""In-memory scene-linear working proxies for interactive grading (D2.2).

One small interface, deep implementation:

    store = ProxyStore(max_side=..., max_bytes=...)
    lin  = store.get(path)          # read-only float32 linear RGB, long edge <= max_side
    out  = store.render(path, recipe)  # apply_recipe on the cached proxy (new array)
    jpeg = encode_preview(out)      # in-memory JPEG bytes for draft frames
    store.stats(); store.clear()

Hidden here: the source decode (raw_render.decode_linear for RAW, sRGB->linear
for JPEG), linear-light downscaling, the LRU keyed by resolved path + mtime +
size + version, the nbytes memory budget, cold-request de-duplication and the
read-only ownership of cached arrays. Callers never handle ndarray lifetimes.

The proxy is a REBUILDABLE in-memory cache: nothing is written to disk, to the
source folder or to recipe.json. Thumbnails keep serving table/playback; they
never masquerade as grading proxies.
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict

import numpy as np
import rawpy
from PIL import Image

from .analysis import linear_to_srgb, srgb_icc_bytes, srgb_to_linear
from .importer import RAW_EXTS
from .preview import PREVIEW_CACHE_VERSION
from .raw_render import (apply_recipe, decode_linear,
                         _normalized_camera_wb)

# Bump when the proxy decode/resize pipeline changes: every key changes, so a
# stale in-memory proxy can never be reused across decode semantics.
PROXY_VERSION = 2

# 1K working image (long edge): the interactive budget is the product goal;
# the committed photo preview is rendered at 2048 from the full decode.
PROXY_MAX_SIDE = 1024
PROXY_MEMORY_BYTES = 384 * 1024 * 1024

DRAFT_JPEG_QUALITY = 80
# The interactive draft is a 1/2 decimation view of the 1K proxy (~512 px long
# edge): the on-screen viewer is ~400-440 px wide, so this is the resolution
# that actually reaches the eye during a drag. The committed 2048 px preview
# is rendered from the full decode through the SAME apply_recipe.
DRAFT_SUBSAMPLE = 2
_DEFAULT_WB = object()


class ProxyDecodeError(RuntimeError):
    """A proxy could not be decoded; no cache entry or placeholder is left."""


class ProxyDecodeCancelled(ProxyDecodeError):
    """The caller cancelled while waiting for a cold proxy decode."""


def _resize_linear(lin, max_side):
    """Linear-light RGB downscale to a bounded long edge (no tone/transfer)."""
    lin = np.asarray(lin, dtype=np.float32)
    h, w = lin.shape[:2]
    scale = min(1.0, float(max_side) / max(h, w, 1))
    if scale >= 1.0:
        return np.ascontiguousarray(lin)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    channels = []
    for c in range(lin.shape[2]):
        plane = Image.fromarray(np.ascontiguousarray(lin[..., c]), mode="F")
        channels.append(np.asarray(plane.resize(size, Image.LANCZOS),
                                   dtype=np.float32))
    return np.ascontiguousarray(
        np.clip(np.stack(channels, axis=-1), 0.0, 1.0), dtype=np.float32)


def _decode_to_proxy(path, max_side, camera_wb=None):
    """Decode a source frame into a bounded LINEAR proxy (never bytes/JPEG)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in RAW_EXTS:
        with rawpy.imread(path) as raw:
            lin = decode_linear(raw, camera_wb=camera_wb)
    else:
        with Image.open(path) as img:
            rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
        lin = srgb_to_linear(rgb)
    return _resize_linear(lin, max_side)


def encode_preview(lin, quality=DRAFT_JPEG_QUALITY):
    """Linear RGB -> in-memory sRGB JPEG bytes (draft frames never hit disk)."""
    rgb8 = (linear_to_srgb(np.asarray(lin, dtype=np.float32)) * 255.0
            + 0.5).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgb8, "RGB").save(
        buf, format="JPEG", quality=quality, icc_profile=srgb_icc_bytes())
    return buf.getvalue()


class ProxyStore:
    """Thread-safe LRU of scene-linear proxies with one decode per cold key."""

    def __init__(self, max_side=PROXY_MAX_SIDE, max_bytes=PROXY_MEMORY_BYTES,
                 camera_wb=None):
        if max_side <= 0:
            raise ValueError("max_side must be positive")
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.max_side = int(max_side)
        self.max_bytes = int(max_bytes)
        self.camera_wb = _normalized_camera_wb(camera_wb)
        self._lock = threading.Lock()
        self._entries = OrderedDict()   # key -> read-only ndarray
        self._inflight = {}             # (key, epoch) -> flight dict
        self._bytes = 0
        self._epoch = 0   # bumps on clear(): old inflight decodes never commit
        # Serializes the spawn -> registration -> collector-start critical
        # section against clear()'s sweep, so clear can never miss a child
        # that was spawned but not yet registered. Never held while waiting
        # on the cache lock.
        self._spawn_lock = threading.Lock()
        self._tasks = []  # flights owning a live child (proc/collector/temp)
        self._stats = {"cold_decodes": 0, "hits": 0, "evictions": 0,
                       "renders": 0, "failures": 0, "stale_decodes": 0,
                       "last_decode_ms": None, "last_render_ms": None}

    # ------------------------------------------------------------- key/state
    def key(self, path, camera_wb=_DEFAULT_WB):
        st = os.stat(path)
        norm = os.path.normcase(os.path.realpath(os.path.abspath(path)))
        wb = (self.camera_wb if camera_wb is _DEFAULT_WB else
              _normalized_camera_wb(camera_wb))
        return (PROXY_VERSION, PREVIEW_CACHE_VERSION, self.max_side, wb, norm,
                int(st.st_mtime_ns), int(st.st_size))

    def __len__(self):
        with self._lock:
            return len(self._entries)

    @property
    def bytes(self):
        with self._lock:
            return self._bytes

    # ----------------------------------------------------------- flight state
    def _new_flight_locked(self, flight_key):
        """Create and register a flight; the caller holds `_lock`."""
        flight = {"flight_key": flight_key, "event": threading.Event(),
                  "error": None, "proc": None, "collector": None, "out": None}
        self._inflight[flight_key] = flight
        return flight

    def _finish_flight(self, flight, message=None):
        """Drop THIS flight by identity and wake every waiter.

        The identity (not just the key) is checked so a failure of an old
        owner can never remove a flight registered after it.
        """
        with self._lock:
            flight_key = flight["flight_key"]
            if self._inflight.get(flight_key) is flight:
                self._inflight.pop(flight_key, None)
            self._tasks = [f for f in self._tasks if f is not flight]
        if message is not None:
            flight["error"] = message
        flight["event"].set()

    @staticmethod
    def _unlink(path):
        if not path:
            return
        try:
            os.unlink(path)
        except OSError:
            pass

    @staticmethod
    def _kill_and_reap(proc):
        """Terminate, reap and close a child that no collector owns."""
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=10.0)
        except Exception:
            pass
        try:
            proc.stderr.close()
        except Exception:
            pass

    # ------------------------------------------------------------------ get
    def get(self, path, camera_wb=None):
        """Return the read-only linear proxy for `path`, decoding at most once.

        Concurrent cold requests for the SAME key share a single decode; the
        waiters receive the same array or the same failure. A failed decode
        leaves no entry and no permanent in-flight marker.
        """
        wb = self.camera_wb if camera_wb is None else _normalized_camera_wb(camera_wb)
        key = self.key(path, wb)
        with self._lock:
            arr = self._entries.get(key)
            if arr is not None:
                self._entries.move_to_end(key)
                self._stats["hits"] += 1
                return arr
            # flights are keyed by epoch: after clear() a request can never
            # join a decode started for the previous project
            epoch = self._epoch
            flight_key = (key, epoch)
            flight = self._inflight.get(flight_key)
            owner = flight is None
            if owner:
                flight = self._new_flight_locked(flight_key)
        if not owner:
            flight["event"].wait()
            with self._lock:
                arr = self._entries.get(key)
                if arr is not None:
                    self._entries.move_to_end(key)
                    self._stats["hits"] += 1
                    return arr
                error = flight["error"]
            raise ProxyDecodeError(error or "proxy decode failed")
        started = time.perf_counter()
        try:
            arr = _decode_to_proxy(path, self.max_side, wb)
            arr.setflags(write=False)
            with self._lock:
                if epoch != self._epoch:
                    # a project switch cleared the store while this decode
                    # was running: the OLD array must never re-enter it
                    self._stats["stale_decodes"] += 1
                else:
                    self._entries[key] = arr
                    self._bytes += arr.nbytes
                    self._evict_locked()
                    self._stats["cold_decodes"] += 1
                    self._stats["last_decode_ms"] = round(
                        (time.perf_counter() - started) * 1000.0, 2)
            return arr
        except Exception as e:
            with self._lock:
                self._stats["failures"] += 1
            flight["error"] = f"{type(e).__name__}: {e}"
            raise ProxyDecodeError(flight["error"]) from e
        finally:
            self._finish_flight(flight, flight["error"])

    # ------------------------------------------------- cancellable decode
    def _spawn_decode(self, path, camera_wb=None):
        """Start a killable child that writes the identical linear proxy."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        fd, out = tempfile.mkstemp(prefix="lapse_proxy_", suffix=".npy")
        os.close(fd)
        try:
            env = dict(os.environ)
            env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            args = [sys.executable, "-m", "lapse.proxy_decode_child",
                    path, str(self.max_side), out]
            if camera_wb is not None:
                args.append(json.dumps(camera_wb))
            proc = subprocess.Popen(
                args,
                cwd=root, env=env, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, creationflags=flags)
        except BaseException:
            self._unlink(out)
            raise
        return proc, out

    def _decode_sync_cancellable(self, path, key, epoch, flight, cancel,
                                 camera_wb=None):
        """Fast sources (JPEG): synchronous decode, cancel at the boundaries."""
        if cancel.is_set():
            self._finish_flight(flight, "cancelled")
            raise ProxyDecodeCancelled("cancelled")
        started = time.perf_counter()
        try:
            arr = _decode_to_proxy(path, self.max_side, camera_wb)
            arr.setflags(write=False)
            with self._lock:
                if epoch != self._epoch:
                    self._stats["stale_decodes"] += 1
                else:
                    self._entries[key] = arr
                    self._bytes += arr.nbytes
                    self._evict_locked()
                    self._stats["cold_decodes"] += 1
                    self._stats["last_decode_ms"] = round(
                        (time.perf_counter() - started) * 1000.0, 2)
            return arr
        except Exception as e:
            with self._lock:
                self._stats["failures"] += 1
            flight["error"] = f"{type(e).__name__}: {e}"
            raise ProxyDecodeError(flight["error"]) from e
        finally:
            self._finish_flight(flight, flight["error"])

    def _collect_decode(self, key, epoch, flight, pending, proc, out):
        """Background collector: cache a finished child decode."""
        started = time.perf_counter()
        try:
            rc = proc.wait()
            if rc != 0:
                err = (proc.stderr.read() or b"").decode(
                    "utf-8", "replace")[-500:]
                pending["error"] = (f"proxy decode child failed "
                                    f"({rc}): {err}")
                with self._lock:
                    self._stats["failures"] += 1
            else:
                arr = np.load(out, allow_pickle=False)
                arr = np.ascontiguousarray(arr, dtype=np.float32)
                arr.setflags(write=False)
                with self._lock:
                    if epoch != self._epoch:
                        self._stats["stale_decodes"] += 1
                    else:
                        self._entries[key] = arr
                        self._bytes += arr.nbytes
                        self._evict_locked()
                        self._stats["cold_decodes"] += 1
                        self._stats["last_decode_ms"] = round(
                            (time.perf_counter() - started) * 1000.0, 2)
                pending["arr"] = arr
        except Exception as e:
            pending["error"] = f"{type(e).__name__}: {e}"
            with self._lock:
                self._stats["failures"] += 1
        finally:
            # cleanup order matters: the task stays visible to clear() until
            # its temp file is gone, so clear() can never return early
            try:
                proc.stderr.close()
            except Exception:
                pass
            self._unlink(out)
            pending["done"].set()
            self._finish_flight(flight, pending["error"])

    def get_cancellable(self, path, cancel, camera_wb=None):
        """Like get(), but a cancel abandons the WAIT for a child decode.

        The child keeps decoding and the collector caches its identical
        proxy; the caller returns as soon as the cancel event is observed.
        A second visual run can only start after its worker has stopped.
        """
        wb = self.camera_wb if camera_wb is None else _normalized_camera_wb(camera_wb)
        key = self.key(path, wb)
        with self._lock:
            arr = self._entries.get(key)
            if arr is not None:
                self._entries.move_to_end(key)
                self._stats["hits"] += 1
                return arr
            epoch = self._epoch
            flight_key = (key, epoch)
            flight = self._inflight.get(flight_key)
            owner = flight is None
            if owner:
                flight = self._new_flight_locked(flight_key)
        if not owner:
            while not flight["event"].wait(0.02):
                if cancel.is_set():
                    raise ProxyDecodeCancelled("cancelled")
            with self._lock:
                arr = self._entries.get(key)
                if arr is not None:
                    self._entries.move_to_end(key)
                    self._stats["hits"] += 1
                    return arr
                error = flight["error"]
            raise ProxyDecodeError(error or "proxy decode failed")
        if cancel.is_set():
            self._finish_flight(flight, "cancelled")
            raise ProxyDecodeCancelled("cancelled")
        # JPEG/DNG-less sources decode in milliseconds; the process boundary
        # would dominate. Only slow RAW decodes need a killable child.
        ext = os.path.splitext(path)[1].lower()
        if ext not in RAW_EXTS:
            return self._decode_sync_cancellable(
                path, key, epoch, flight, cancel, wb)
        pending = {"done": threading.Event(), "arr": None, "error": None}
        start_error = None
        # clear() holds this same lock for its whole sweep: the child is either
        # registered before that sweep, or this spawner sees the new epoch and
        # never creates a child at all.
        with self._spawn_lock:
            if epoch != self._epoch:
                self._finish_flight(flight, "cancelled")
                raise ProxyDecodeCancelled("cancelled")
            try:
                proc, out = self._spawn_decode(path, wb)
            except Exception as e:
                message = f"{type(e).__name__}: {e}"
                with self._lock:
                    self._stats["failures"] += 1
                self._finish_flight(flight, message)
                raise ProxyDecodeError(message) from e
            with self._lock:
                flight["proc"], flight["out"] = proc, out
                self._tasks.append(flight)
                collector = threading.Thread(
                    target=self._collect_decode,
                    args=(key, epoch, flight, pending, proc, out),
                    daemon=True)
                try:
                    collector.start()
                except Exception as e:
                    start_error = e
                else:
                    flight["collector"] = collector
            if start_error is not None:
                # the child exists but no collector can ever own its cleanup:
                # reap it, drop its temp file, then wake every waiter
                self._kill_and_reap(proc)
                self._unlink(out)
                with self._lock:
                    self._stats["failures"] += 1
                message = f"{type(start_error).__name__}: {start_error}"
                self._finish_flight(flight, message)
                raise ProxyDecodeError(message) from start_error
        while not pending["done"].wait(0.02):
            if cancel.is_set():
                raise ProxyDecodeCancelled("cancelled")
        if pending["error"]:
            raise ProxyDecodeError(pending["error"])
        return pending["arr"]

    def render_cancellable(self, path, recipe, cancel):
        recipe = recipe or {}
        lin = self.get_cancellable(path, cancel, recipe.get("_camera_wb"))
        return self._render_linear(lin, recipe, base_tone=
                                   os.path.splitext(path)[1].lower() in RAW_EXTS)

    def _evict_locked(self):
        while self._bytes > self.max_bytes and self._entries:
            _key, arr = self._entries.popitem(last=False)
            self._bytes -= arr.nbytes
            self._stats["evictions"] += 1

    # --------------------------------------------------------------- render
    def render(self, path, recipe):
        """Proxy + apply_recipe -> a NEW linear array (shared proxy untouched)."""
        recipe = recipe or {}
        lin = self.get(path, recipe.get("_camera_wb"))
        return self._render_linear(lin, recipe, base_tone=
                                   os.path.splitext(path)[1].lower() in RAW_EXTS)

    def render_draft(self, path, recipe):
        """Interactive draft: apply_recipe on the 1/2 decimated proxy view.

        The proxy itself stays 1K; only the bytes that go over the bridge are
        decimated. Same canonical operator and order as the committed preview.
        """
        recipe = recipe or {}
        lin = self.get(path, recipe.get("_camera_wb"))[
            ::DRAFT_SUBSAMPLE, ::DRAFT_SUBSAMPLE]
        return self._render_linear(lin, recipe, base_tone=
                                   os.path.splitext(path)[1].lower() in RAW_EXTS)

    def _render_linear(self, lin, recipe, base_tone=True):
        started = time.perf_counter()
        out = apply_recipe(lin, recipe or {}, base_tone=base_tone)
        with self._lock:
            self._stats["renders"] += 1
            self._stats["last_render_ms"] = round(
                (time.perf_counter() - started) * 1000.0, 2)
        return out

    # ------------------------------------------------------------ lifecycle
    def stats(self):
        with self._lock:
            out = dict(self._stats)
            out.update(entries=len(self._entries), bytes=self._bytes,
                       max_bytes=self.max_bytes, max_side=self.max_side)
            return out

    def set_camera_wb(self, camera_wb):
        """Lock the proxy decode WB for a sequence and retire old pixels."""
        wb = _normalized_camera_wb(camera_wb)
        self._clear(wb)

    def clear(self):
        self._clear()

    def _clear(self, next_wb="__keep__"):
        """Drop every cached proxy AND reclaim in-flight child decodes.

        Returns only after every old-epoch child has been terminated and
        reaped, its collector has finished (temp file removed), and the epoch
        guard prevents any old result from being inserted again. The cache
        lock is never held while waiting on a process or a thread.
        """
        with self._spawn_lock:
            with self._lock:
                if next_wb != "__keep__":
                    if next_wb == self.camera_wb:
                        return
                    self.camera_wb = next_wb
                self._epoch += 1
                self._entries.clear()
                self._bytes = 0
                tasks = list(self._tasks)
            for flight in tasks:
                self._terminate_task(flight)

    def _terminate_task(self, flight):
        """Kill one child decode and wait for its collector's cleanup."""
        proc = flight["proc"]
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
        collector = flight["collector"]
        if collector is not None and collector is not threading.current_thread():
            collector.join()
            return
        # defensive: a registered task always has a started collector, but if
        # one is missing this thread owns the child and temp file
        if proc is not None:
            self._kill_and_reap(proc)
        self._unlink(flight["out"])
        self._finish_flight(flight, flight["error"] or "cancelled")


def demo() -> None:
    """Runnable check on a real source if present: one cold decode, then a hit."""
    import glob
    paths = sorted(glob.glob(
        r"<FOOTAGE>\*.ARW"))
    if not paths:
        print("proxy demo skipped: sunset RAW series not available")
        return
    store = ProxyStore(max_side=512, max_bytes=64 * 1024 * 1024)
    a = store.get(paths[0])
    b = store.get(paths[0])
    assert a is b and not a.flags.writeable
    assert max(a.shape[:2]) <= 512 and a.dtype == np.float32
    out = store.render(paths[0], {"exposure": 1.0})
    assert float(out.mean()) > float(a.mean())
    print(f"proxy OK: {a.shape} {a.nbytes / 1e6:.1f} MB, "
          f"stats={store.stats()}")


if __name__ == "__main__":
    demo()
