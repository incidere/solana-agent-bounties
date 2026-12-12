"""Deterministic & property tests for batch_within(K, D) invariants."""

import asyncio
import pytest

from batch_within import batch_within


async def _fast_upstream(count: int, delay: float = 0.001):
    for i in range(count):
        await asyncio.sleep(delay)
        yield i


async def _burst_then_stall_upstream():
    yield 0
    yield 1
    await asyncio.sleep(0.08)  # longer than D=0.03
    yield 2


@pytest.mark.parametrize("k,total", [(1, 7), (3, 10), (4, 12), (5, 13)])
def test_exact_k_or_final_chunk_under_slow_downstream(k, total):
    async def run():
        chunks = []
        async for batch in batch_within(_fast_upstream(total, delay=0.001), max_items=k, window_duration=0.5):
            assert len(batch) > 0, "must never emit empty chunk"
            assert len(batch) <= k, "must never exceed K"
            chunks.append(batch)
            await asyncio.sleep(0.01)  # simulate slow downstream pull backpressure
        return chunks

    chunks = asyncio.run(run())
    flattened = [x for c in chunks for x in c]
    assert flattened == list(range(total))
    for c in chunks[:-1]:
        assert len(c) == k


def test_window_d_flushes_without_starvation():
    async def run():
        chunks = []
        async for batch in batch_within(_burst_then_stall_upstream(), max_items=5, window_duration=0.03):
            assert len(batch) > 0
            chunks.append(batch)
        return chunks

    chunks = asyncio.run(run())
    assert chunks == [[0, 1], [2]]


def test_empty_upstream_emits_nothing():
    async def empty():
        if False:
            yield 0

    async def run():
        return [c async for c in batch_within(empty(), max_items=3, window_duration=0.02)]

    assert asyncio.run(run()) == []
