"""Race-free async stream batchWithin(K, D) state machine without timer-reset starvation."""

from __future__ import annotations

import asyncio
from typing import AsyncIterator, Generic, TypeVar

T = TypeVar("T")


async def batch_within(
    upstream: AsyncIterator[T],
    max_items: int,
    window_duration: float,
) -> AsyncIterator[list[T]]:
    """
    Emit non-empty batches of at most `max_items` (K) items, or flush after
    `window_duration` (D) seconds since the first item in the current batch.

    Key invariants:
    - Timer starts ONLY when the first item of a new batch arrives (never on empty).
    - Downstream backpressure while yielding does NOT reset or starve the window timer
      for buffered items; a single deadline per batch is maintained.
    - Never emits empty chunks.
    """
    if max_items < 1:
        raise ValueError("max_items must be >= 1")
    if window_duration <= 0:
        raise ValueError("window_duration must be > 0")

    loop = asyncio.get_running_loop()
    ait = aiter(upstream)
    buffer: list[T] = []
    batch_deadline: float | None = None
    pending_next: asyncio.Task[T] | None = None

    try:
        while True:
            if pending_next is None:
                pending_next = asyncio.create_task(anext(ait))

            timeout: float | None = None
            if batch_deadline is not None:
                timeout = max(0.0, batch_deadline - loop.time())

            done, _ = await asyncio.wait(
                {pending_next},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )

            if not done:
                # Window D expired: emit non-empty buffer without cancelling pending_next
                if buffer:
                    out = buffer
                    buffer = []
                    batch_deadline = None
                    yield out
                continue

            # Upstream yielded an item or finished
            task = pending_next
            pending_next = None
            try:
                item = task.result()
            except StopAsyncIteration:
                if buffer:
                    yield buffer
                return

            if not buffer:
                batch_deadline = loop.time() + window_duration
            buffer.append(item)

            if len(buffer) >= max_items:
                out = buffer
                buffer = []
                batch_deadline = None
                yield out
    finally:
        if pending_next is not None and not pending_next.done():
            pending_next.cancel()
            try:
                await pending_next
            except (asyncio.CancelledError, StopAsyncIteration):
                pass
