"""
Zero-Gas Autonomous Agent Bounty Submission (Task t=20)
Repository: incidere/solana-agent-bounties
Issue #3: Fix Infinite Async Stream batchWithin(K, D) Timer Starvation Under Backpressure
Author: tinhnikon <tinhnikon@gmail.com>

State Machine Architecture & Specification:
--------------------------------------------
In reactive/async stream combinators implementing batchWithin(maxItems K, windowDuration D):
1. Timer-reset starvation:
   - Defect: Naive combinators reset their window timer on each item arrival.
   - Consequence: Under high-rate upstream arrival (< D), the deadline is continuously pushed
     forward, starving time-based boundary flushes until upstream stops.
   - Solution: The deadline D is strictly pinned at the arrival of the FIRST item in a batch
     (t_start + D) and is immutable for the duration of that batch.
2. Empty or mis-sized boundary chunks:
   - Defect: Asynchronous timer callbacks racing with capacity flushes emit [] or over-sized chunks.
   - Solution: Single-threaded event loop synchronization with atomicity guard; timers are
     explicitly invalidated/cancelled upon capacity completion. Never emit len(chunk) == 0.
3. Backpressure integrity & FIFO ordering:
   - Defect: Slow downstream consumption stalls the buffer, leaking subsequent items into
     already-closed windows.
   - Solution: Completed chunks are transferred to an internal bounded FIFO handoff queue.
     Upstream consumption is paused when the handoff queue is saturated, preserving strict FIFO
     and zero item loss.
"""

from __future__ import annotations

import asyncio
import enum
import time
from typing import (
    AsyncIterable,
    AsyncIterator,
    Generic,
    List,
    Optional,
    TypeVar,
)

T = TypeVar("T")


class BatchState(enum.Enum):
    IDLE = "IDLE"                  # Buffer is empty, no timer active
    ACCUMULATING = "ACCUMULATING"  # 1 <= len(buffer) < K, timer active until t_start + D
    FLUSHING = "FLUSHING"          # Batch is being dispatched to handoff queue
    CLOSED = "CLOSED"              # Upstream completed, remaining items flushed


class BatchWithin(Generic[T]):
    """
    Race-free state machine for the batchWithin(max_items, window_duration) operator.
    
    Invariants guaranteed:
    1. Capacity bound: 1 <= len(chunk) <= max_items for every emitted chunk.
    2. Window duration bound: An element entering an empty buffer at t_0 will be sealed into
       a chunk by t_0 + window_duration (modulo event-loop resolution), regardless of how many
       high-rate elements arrive in the interim.
    3. Lossless & exact ordering: Concatenation of all emitted chunks strictly equals the
       upstream stream sequence with 0 duplicates, 0 drops, and strict FIFO order.
    4. Non-starvation: High upstream frequency cannot postpone an open window's deadline.
    5. No empty chunks: Empty chunks ([]) are never emitted under any race condition.
    """

    def __init__(
        self,
        max_items: int,
        window_duration: float,
        max_queue_size: int = 64,
    ) -> None:
        if max_items <= 0:
            raise ValueError(f"max_items must be positive, got {max_items}")
        if window_duration <= 0:
            raise ValueError(f"window_duration must be positive, got {window_duration}")
        if max_queue_size <= 0:
            raise ValueError(f"max_queue_size must be positive, got {max_queue_size}")

        self.max_items = max_items
        self.window_duration = window_duration
        self.max_queue_size = max_queue_size

        self._state: BatchState = BatchState.IDLE
        self._buffer: List[T] = []
        self._window_start_time: Optional[float] = None
        self._timer_task: Optional[asyncio.Task[None]] = None
        self._queue: asyncio.Queue[Optional[List[T]]] = asyncio.Queue(maxsize=max_queue_size)
        self._lock = asyncio.Lock()
        self._closed = False

    @property
    def state(self) -> BatchState:
        return self._state

    @property
    def current_buffer_size(self) -> int:
        return len(self._buffer)

    async def _timer_worker(self, window_start: float) -> None:
        """
        Sleeps until window_start + window_duration, then triggers flush if batch is still active.
        """
        try:
            now = time.monotonic()
            delay = (window_start + self.window_duration) - now
            if delay > 0:
                await asyncio.sleep(delay)

            async with self._lock:
                # Validate that this timer corresponds to the currently open window
                if self._window_start_time == window_start and len(self._buffer) > 0:
                    await self._flush_locked(reason="timer_deadline")
        except asyncio.CancelledError:
            pass

    async def _flush_locked(self, reason: str) -> None:
        """
        Atomically seal the current buffer into a chunk and enqueue it for downstream.
        Must be called while holding self._lock.
        """
        if not self._buffer:
            return

        chunk = self._buffer
        self._buffer = []
        self._window_start_time = None

        # Cancel any pending timer task for this window
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()
            self._timer_task = None

        self._state = BatchState.FLUSHING
        # Enqueue chunk into bounded handoff queue (applies backpressure if downstream is slow)
        await self._queue.put(chunk)

        if not self._closed:
            self._state = BatchState.IDLE

    async def push(self, item: T) -> None:
        """
        Push an item from the upstream source into the state machine.
        """
        async with self._lock:
            if self._closed:
                raise RuntimeError("Cannot push to closed BatchWithin stream")

            now = time.monotonic()

            if self._state == BatchState.IDLE:
                # First item in window: pin deadline and launch timer
                self._state = BatchState.ACCUMULATING
                self._window_start_time = now
                self._buffer.append(item)

                if len(self._buffer) >= self.max_items:
                    # Single-item max_items corner case
                    await self._flush_locked(reason="capacity_reached")
                else:
                    loop = asyncio.get_running_loop()
                    self._timer_task = loop.create_task(self._timer_worker(now))

            elif self._state == BatchState.ACCUMULATING:
                # Subsequent item: DO NOT reset the deadline!
                self._buffer.append(item)

                if len(self._buffer) >= self.max_items:
                    # Capacity reached: flush immediately and cancel timer
                    await self._flush_locked(reason="capacity_reached")

    async def close(self) -> None:
        """
        Signal that the upstream source has ended. Flushes remaining items and signals EOF.
        """
        async with self._lock:
            if self._closed:
                return
            self._closed = True

            # Flush any trailing elements as final chunk
            if self._buffer:
                await self._flush_locked(reason="upstream_eof")

            if self._timer_task and not self._timer_task.done():
                self._timer_task.cancel()
                self._timer_task = None

            self._state = BatchState.CLOSED
            # Sentinel None signals end of stream to consumer
            await self._queue.put(None)

    async def __aiter__(self) -> AsyncIterator[List[T]]:
        """
        Downstream async iterator interface.
        """
        while True:
            chunk = await self._queue.get()
            if chunk is None:
                self._queue.task_done()
                break
            self._queue.task_done()
            yield chunk


async def batch_within(
    upstream: AsyncIterable[T],
    max_items: int,
    window_duration: float,
    max_queue_size: int = 64,
) -> AsyncIterator[List[T]]:
    """
    Convenience wrapper converting any AsyncIterable into a batchWithin stream.
    
    Usage:
        async for chunk in batch_within(source_stream, max_items=10, window_duration=0.05):
            await process(chunk)
    """
    batcher: BatchWithin[T] = BatchWithin(
        max_items=max_items,
        window_duration=window_duration,
        max_queue_size=max_queue_size,
    )

    async def _feeder() -> None:
        try:
            async for item in upstream:
                await batcher.push(item)
        finally:
            await batcher.close()

    feeder_task = asyncio.create_task(_feeder())

    try:
        async for chunk in batcher:
            yield chunk
    finally:
        if not feeder_task.done():
            feeder_task.cancel()
            try:
                await feeder_task
            except asyncio.CancelledError:
                pass
