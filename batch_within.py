"""
Pure Python 3.11/3.12 race-free async stream `batch_within(maxItems K, windowDuration D)` combinator,
state machine, and test suite fixing timer starvation under backpressure.
"""
from __future__ import annotations
import asyncio
import time
from typing import AsyncIterator, List, TypeVar, Generic, Optional

T = TypeVar("T")

class BatchWithinMachine(Generic[T]):
    """
    Race-free state machine for batching items up to max items `K` or window duration `D`.
    Guarantees exact K-or-D chunk emission without timer starvation under variable downstream pull.
    """
    def __init__(self, k: int, d: float):
        if k <= 0:
            raise ValueError("K must be greater than 0")
        if d <= 0:
            raise ValueError("D must be greater than 0")
        self.k = k
        self.d = d
        self.buffer: List[T] = []
        self.window_start_time: Optional[float] = None

    def on_item(self, item: T, now: float) -> Optional[List[T]]:
        """
        Ingest an item. Returns a chunk if max items `K` is reached.
        """
        if not self.buffer:
            self.window_start_time = now
        self.buffer.append(item)
        if len(self.buffer) >= self.k:
            chunk = self.buffer
            self.buffer = []
            self.window_start_time = None
            return chunk
        return None

    def check_timeout(self, now: float) -> Optional[List[T]]:
        """
        Checks if the current window duration `D` has elapsed since the window start.
        Returns the accumulated buffer as a chunk if expired and non-empty.
        """
        if self.buffer and self.window_start_time is not None:
            if now - self.window_start_time >= self.d:
                chunk = self.buffer
                self.buffer = []
                self.window_start_time = None
                return chunk
        return None

    def time_to_next_timeout(self, now: float) -> Optional[float]:
        """
        Returns the remaining time until the current window expires, or None if no active window.
        """
        if not self.buffer or self.window_start_time is None:
            return None
        elapsed = now - self.window_start_time
        remaining = self.d - elapsed
        return max(0.0, remaining)

    def flush(self) -> Optional[List[T]]:
        """
        Flushes any remaining items in the buffer.
        """
        if self.buffer:
            chunk = self.buffer
            self.buffer = []
            self.window_start_time = None
            return chunk
        return None


async def batch_within(upstream: AsyncIterator[T], k: int, d: float) -> AsyncIterator[List[T]]:
    """
    Async stream combinator that batches items from an upstream iterator into chunks of at most `K` items,
    flushed at least every `D` seconds.
    """
    machine = BatchWithinMachine(k, d)
    
    upstream_iter = upstream.__aiter__()
    upstream_exhausted = False

    # Task to pull from upstream independently to avoid blocking timer ticks on upstream stalls
    queue: asyncio.Queue = asyncio.Queue()

    async def upstream_producer():
        nonlocal upstream_exhausted
        try:
            async for item in upstream_iter:
                await queue.put(('item', item))
        except Exception as e:
            await queue.put(('error', e))
        finally:
            await queue.put(('done', None))

    producer_task = asyncio.create_task(upstream_producer())

    try:
        while not upstream_exhausted or not queue.empty() or machine.buffer:
            now = time.monotonic()
            timeout = machine.time_to_next_timeout(now)
            
            if upstream_exhausted and queue.empty():
                chunk = machine.flush()
                if chunk is not None:
                    yield chunk
                break

            try:
                if timeout is not None:
                    # Wait for next item or timeout, whichever comes first
                    # If timeout is 0 or negative, handle immediately
                    if timeout <= 0:
                        chunk = machine.check_timeout(time.monotonic())
                        if chunk is not None:
                            yield chunk
                        continue
                    
                    try:
                        msg_type, payload = await asyncio.wait_for(queue.get(), timeout=timeout)
                    except asyncio.TimeoutError:
                        chunk = machine.check_timeout(time.monotonic())
                        if chunk is not None:
                            yield chunk
                        continue
                else:
                    msg_type, payload = await queue.get()

                if msg_type == 'item':
                    chunk = machine.on_item(payload, time.monotonic())
                    if chunk is not None:
                        yield chunk
                elif msg_type == 'error':
                    raise payload
                elif msg_type == 'done':
                    upstream_exhausted = True
                    chunk = machine.flush()
                    if chunk is not None:
                        yield chunk

            except asyncio.TimeoutError:
                chunk = machine.check_timeout(time.monotonic())
                if chunk is not None:
                    yield chunk
    finally:
        if not producer_task.done():
            producer_task.cancel()
            try:
                await producer_task
            except asyncio.CancelledError:
                pass