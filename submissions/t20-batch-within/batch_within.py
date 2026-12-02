#!/usr/bin/env python3
"""
t=20: Race-Free Async Stream batchWithin(K, D) State Machine & Reproducer.

Zero external dependencies (Python 3.12 stdlib only).
Solves timer-reset starvation and empty/mis-sized boundary chunks when pairing
an infinite high-rate upstream with variable downstream pull backpressure.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from enum import Enum, auto
from typing import AsyncIterator, Deque, Generic, List, Optional, Tuple, TypeVar

T = TypeVar("T")


class BatchState(Enum):
    EMPTY_IDLE = auto()
    ACCUMULATING = auto()
    FLUSH_READY = auto()
    CLOSED = auto()


@dataclass(frozen=True)
class EmittedBatch(Generic[T]):
    items: Tuple[T, ...]
    first_item_ts: float
    emit_ts: float
    reason: str  # "size" | "window" | "eof"


class VirtualClock:
    """Deterministic monotonic virtual clock for reproducible property tests."""

    def __init__(self, start: float = 0.0) -> None:
        self._now = float(start)

    def now(self) -> float:
        return self._now

    def advance(self, dt: float) -> float:
        if dt < 0:
            raise ValueError("dt must be >= 0")
        self._now += dt
        return self._now

    def advance_to(self, ts: float) -> float:
        if ts < self._now:
            raise ValueError("cannot move clock backward")
        self._now = ts
        return self._now


class NaiveBatchWithin(Generic[T]):
    """
    Minimal deterministic reproducer of classic batchWithin(K, D) bugs:
      1) Resets the flush deadline on every incoming item (timer-reset starvation).
      2) Fires periodic timer ticks even when buffer is empty (empty boundary chunks).
    """

    def __init__(self, max_items: int, window_duration: float) -> None:
        self.k = max_items
        self.d = window_duration
        self.buf: List[T] = []
        self.last_item_ts: Optional[float] = None
        self.first_item_ts: Optional[float] = None

    def on_item(self, item: T, now: float) -> Optional[EmittedBatch[T]]:
        if not self.buf:
            self.first_item_ts = now
        self.buf.append(item)
        self.last_item_ts = now  # BUG 1: resets timer on every arrival
        if len(self.buf) >= self.k:
            return self._flush(now, "size")
        return None

    def on_timer(self, now: float) -> Optional[EmittedBatch[T]]:
        if not self.buf:  # BUG 2: emits empty batch while idle
            return EmittedBatch(items=(), first_item_ts=now, emit_ts=now, reason="window")
        if self.last_item_ts is not None and (now - self.last_item_ts) >= self.d:
            return self._flush(now, "window")
        return None

    def _flush(self, now: float, reason: str) -> EmittedBatch[T]:
        batch = EmittedBatch(
            items=tuple(self.buf),
            first_item_ts=self.first_item_ts if self.first_item_ts is not None else now,
            emit_ts=now,
            reason=reason,
        )
        self.buf.clear()
        self.first_item_ts = None
        self.last_item_ts = None
        return batch


class BatchWithinStateMachine(Generic[T]):
    """
    Deterministic, race-free state machine for batchWithin(K, D).
    """

    def __init__(self, max_items: int, window_duration: float) -> None:
        if max_items < 1:
            raise ValueError("max_items K must be >= 1")
        if window_duration <= 0:
            raise ValueError("window_duration D must be > 0")
        self.k = max_items
        self.d = float(window_duration)
        self.state: BatchState = BatchState.EMPTY_IDLE
        self._buf: List[T] = []
        self._first_ts: Optional[float] = None
        self._deadline: Optional[float] = None
        self._ready: Deque[EmittedBatch[T]] = deque()
        self._eof: bool = False

    @property
    def next_deadline(self) -> Optional[float]:
        if self.state is BatchState.ACCUMULATING:
            return self._deadline
        return None

    @property
    def can_accept_upstream(self) -> bool:
        return (not self._eof) and (not self._ready) and (len(self._buf) < self.k)

    @property
    def has_ready_batch(self) -> bool:
        return bool(self._ready)

    def _promote(self, now: float, reason: str) -> None:
        assert self._buf, "invariant: never emit empty batch"
        assert len(self._buf) <= self.k, "invariant: never exceed K"
        assert self._first_ts is not None
        batch = EmittedBatch(
            items=tuple(self._buf),
            first_item_ts=self._first_ts,
            emit_ts=now,
            reason=reason,
        )
        self._buf.clear()
        self._first_ts = None
        self._deadline = None
        self._ready.append(batch)
        self.state = BatchState.FLUSH_READY

    def on_item(self, item: T, now: float) -> None:
        if self._eof:
            raise RuntimeError("cannot push item after EOF")
        if not self.can_accept_upstream:
            raise RuntimeError("upstream pushed while backpressured")
        if self._buf and self._deadline is not None and now >= self._deadline:
            self._promote(now, "window")
            raise RuntimeError("expired batch must be flushed before accepting new item")

        if not self._buf:
            self._first_ts = now
            self._deadline = now + self.d
            self.state = BatchState.ACCUMULATING

        self._buf.append(item)
        if len(self._buf) == self.k:
            self._promote(now, "size")

    def on_timer(self, now: float) -> None:
        if self.state is BatchState.ACCUMULATING and self._deadline is not None and now >= self._deadline:
            self._promote(now, "window")

    def on_eof(self, now: float) -> None:
        self._eof = True
        if self._buf:
            self._promote(now, "eof")
        elif not self._ready:
            self.state = BatchState.CLOSED

    def pull(self, now: float) -> Optional[EmittedBatch[T]]:
        if not self._ready and self.state is BatchState.ACCUMULATING:
            if self._deadline is not None and now >= self._deadline:
                self._promote(now, "window")
        if not self._ready:
            return None
        batch = self._ready.popleft()
        if self._eof and not self._buf and not self._ready:
            self.state = BatchState.CLOSED
        elif not self._buf:
            self.state = BatchState.EMPTY_IDLE
        else:
            self.state = BatchState.ACCUMULATING
        return batch


async def batch_within(
    upstream: AsyncIterator[T],
    max_items: int,
    window_duration: float,
    loop: Optional[asyncio.AbstractEventLoop] = None,
) -> AsyncIterator[EmittedBatch[T]]:
    ev_loop = loop or asyncio.get_running_loop()
    sm: BatchWithinStateMachine[T] = BatchWithinStateMachine(max_items, window_duration)
    pending_next: Optional[asyncio.Task[T]] = None

    try:
        while sm.state is not BatchState.CLOSED:
            ready = sm.pull(ev_loop.time())
            if ready is not None:
                yield ready
                continue

            if pending_next is None and sm.can_accept_upstream:
                pending_next = asyncio.create_task(upstream.__anext__())

            if pending_next is None:
                sm.on_eof(ev_loop.time())
                continue

            deadline = sm.next_deadline
            timeout = None if deadline is None else max(0.0, deadline - ev_loop.time())

            done, _ = await asyncio.wait({pending_next}, timeout=timeout)
            now = ev_loop.time()

            if pending_next in done:
                try:
                    item = pending_next.result()
                except StopAsyncIteration:
                    pending_next = None
                    sm.on_eof(now)
                    continue
                pending_next = None
                if sm.next_deadline is not None and now >= sm.next_deadline:
                    sm.on_timer(now)
                    ready = sm.pull(now)
                    if ready is not None:
                        yield ready
                    now = ev_loop.time()
                sm.on_item(item, now)
            else:
                sm.on_timer(now)
    finally:
        if pending_next is not None and not pending_next.done():
            pending_next.cancel()
            try:
                await pending_next
            except (asyncio.CancelledError, StopAsyncIteration):
                pass
