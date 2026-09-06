"""async-queue — bounded non-blocking queue, drop-oldest + overflow counter (ACR-8, tech_design §5.2)."""

from __future__ import annotations

import threading
from collections import deque

DEFAULT_CAPACITY = 1024


class AsyncQueue:
    """Bounded non-blocking queue drained by a background daemon thread.

    enqueue() never blocks the caller: on overflow the OLDEST item is dropped
    and dropped/overflow counters are incremented. flush() drains the remaining
    records and joins the worker before returning. Stats keys mirror the TS
    adapter: {pending, dropped, overflow_count}.
    """

    def __init__(self, drain_fn, capacity: int = DEFAULT_CAPACITY):
        self._drain_fn = drain_fn
        self._capacity = capacity if capacity > 0 else DEFAULT_CAPACITY
        self._buffer: deque = deque()
        self._dropped = 0
        self._overflow = 0
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._closed = False

    def enqueue(self, envelope) -> None:
        """Non-blocking enqueue. On overflow: drop oldest, increment counters."""
        if self._closed:
            return
        with self._lock:
            if len(self._buffer) >= self._capacity:
                self._buffer.popleft()
                self._dropped += 1
                self._overflow += 1
            self._buffer.append(envelope)
        self._start_worker()

    def flush(self) -> None:
        """Drain remaining records and join the worker before returning."""
        while True:
            with self._lock:
                worker = self._worker
                has_pending = bool(self._buffer)
            if not has_pending and worker is None:
                return
            if worker is not None:
                worker.join(timeout=0.05)
            else:
                self._start_worker()

    def close(self) -> None:
        """Close the queue: no further enqueues accepted."""
        self._closed = True

    def stats(self) -> dict:
        with self._lock:
            return {
                "pending": len(self._buffer),
                "dropped": self._dropped,
                "overflow_count": self._overflow,
            }

    def _start_worker(self) -> None:
        with self._lock:
            if self._worker is not None or self._closed:
                return
            t = threading.Thread(target=self._run, daemon=True, name="kylinlogger-drain")
            self._worker = t
            t.start()

    def _run(self) -> None:
        try:
            while True:
                with self._lock:
                    if self._buffer:
                        envelope = self._buffer.popleft()
                    else:
                        self._worker = None
                        return
                try:
                    self._drain_fn(envelope)
                except Exception:
                    pass  # the sink is fail-closed; never kill the drainer
        finally:
            with self._lock:
                if self._worker is threading.current_thread():
                    self._worker = None
