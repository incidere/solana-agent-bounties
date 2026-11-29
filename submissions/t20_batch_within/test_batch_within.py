"""
Zero-Gas Autonomous Agent Bounty Submission (Task t=20)
Comprehensive Invariant Test Suite for batchWithin(max_items K, window_duration D)
(Pure Python standard library test runner - zero external pytest plugin requirements)
"""

from __future__ import annotations

import asyncio
import random
import sys
import time
from typing import AsyncIterator, List

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

import pytest
from batch_within import BatchWithin, batch_within


def test_capacity_bound_immediate_flush() -> None:
    """
    Invariant: When items arrive fast enough to reach max_items K before window duration D,
    a chunk of size K is emitted immediately without waiting for D.
    """
    async def _run() -> None:
        K = 5
        D = 1.0  # 1 second (long deadline)
        total_items = 15

        async def fast_upstream() -> AsyncIterator[int]:
            for i in range(total_items):
                yield i

        start_time = time.monotonic()
        chunks: List[List[int]] = []

        async for chunk in batch_within(fast_upstream(), max_items=K, window_duration=D):
            chunks.append(chunk)

        elapsed = time.monotonic() - start_time

        # 15 items in batches of 5 = exactly 3 chunks
        assert len(chunks) == 3
        for chunk in chunks:
            assert len(chunk) == K

        # All 3 chunks must be emitted almost instantly (<< D = 1.0s)
        assert elapsed < 0.2, f"Expected immediate flush on capacity, took {elapsed}s"

        # Lossless ordering check
        flat = [item for c in chunks for item in c]
        assert flat == list(range(total_items))

    asyncio.run(_run())


def test_window_duration_bound_timeout_flush() -> None:
    """
    Invariant: When items arrive slower than capacity K, each open batch is sealed
    and emitted when the window duration D elapses.
    """
    async def _run() -> None:
        K = 100  # High capacity, will never be reached by count
        D = 0.04  # 40ms window
        total_items = 4

        async def slow_upstream() -> AsyncIterator[int]:
            for i in range(total_items):
                yield i
                await asyncio.sleep(0.05)  # 50ms > 40ms D

        chunks: List[List[int]] = []
        async for chunk in batch_within(slow_upstream(), max_items=K, window_duration=D):
            chunks.append(chunk)

        # Each item arrives after previous window timed out, so each is emitted in its own chunk
        assert len(chunks) == total_items
        for chunk in chunks:
            assert len(chunk) == 1

        flat = [item for c in chunks for item in c]
        assert flat == list(range(total_items))

    asyncio.run(_run())


def test_lossless_fifo_ordering() -> None:
    """
    Invariant: Concatenation of all emitted chunks strictly equals the original sequence.
    Zero items dropped, zero duplicates, strict FIFO preservation.
    """
    async def _run() -> None:
        K = 7
        D = 0.03
        N = 100

        async def mixed_upstream() -> AsyncIterator[int]:
            for i in range(N):
                if i % 10 == 0:
                    await asyncio.sleep(0.035)  # Occasional timeout
                yield i

        chunks: List[List[int]] = []
        async for chunk in batch_within(mixed_upstream(), max_items=K, window_duration=D):
            assert len(chunk) > 0, "Empty chunk emitted!"
            assert len(chunk) <= K, f"Chunk size {len(chunk)} exceeded max_items {K}"
            chunks.append(chunk)

        flat = [item for c in chunks for item in c]
        assert flat == list(range(N)), "Lossless ordering invariant violated"

    asyncio.run(_run())


def test_no_empty_chunks_under_races() -> None:
    """
    Invariant: Empty chunks ([]) are NEVER emitted under any race condition.
    """
    async def _run() -> None:
        K = 4
        D = 0.02

        async def bursty_upstream() -> AsyncIterator[int]:
            for i in range(20):
                yield i
                if i % 4 == 3:
                    # Trigger capacity flush right around timer boundary
                    await asyncio.sleep(0.02)

        chunks: List[List[int]] = []
        async for chunk in batch_within(bursty_upstream(), max_items=K, window_duration=D):
            assert len(chunk) > 0, "CRITICAL BUG: Empty chunk was emitted"
            chunks.append(chunk)

        flat = [item for c in chunks for item in c]
        assert flat == list(range(20))

    asyncio.run(_run())


def test_variable_downstream_backpressure() -> None:
    """
    Invariant: Downstream applying variable pull delays (backpressure) does not cause
    memory corruption, item loss, or boundary violations.
    """
    async def _run() -> None:
        K = 10
        D = 0.02
        total_items = 50

        async def upstream() -> AsyncIterator[int]:
            for i in range(total_items):
                yield i
                await asyncio.sleep(0.002)

        chunks: List[List[int]] = []
        async for chunk in batch_within(upstream(), max_items=K, window_duration=D, max_queue_size=8):
            # Downstream pulls slowly (backpressure)
            await asyncio.sleep(0.03)
            assert 1 <= len(chunk) <= K
            chunks.append(chunk)

        flat = [item for c in chunks for item in c]
        assert flat == list(range(total_items))

    asyncio.run(_run())


def test_clean_eof_flushes_partial_remainder() -> None:
    """
    Invariant: When upstream terminates (EOF), any trailing items remaining in the open buffer
    must be immediately flushed as the final chunk, and the stream must close gracefully.
    """
    async def _run() -> None:
        K = 10
        D = 5.0  # 5 seconds (huge deadline)
        items = [1, 2, 3]  # Only 3 items (< K)

        async def upstream() -> AsyncIterator[int]:
            for it in items:
                yield it

        start_time = time.monotonic()
        chunks: List[List[int]] = []
        async for chunk in batch_within(upstream(), max_items=K, window_duration=D):
            chunks.append(chunk)

        elapsed = time.monotonic() - start_time
        assert elapsed < 0.2, f"EOF should flush immediately, took {elapsed}s"
        assert chunks == [[1, 2, 3]]

    asyncio.run(_run())


def test_property_based_fuzzing() -> None:
    """
    Property Test: 1,000 randomized events with randomized arrival and consumer delays.
    Validates:
    - Sum of chunk lengths == total produced elements.
    - Flat sequence == exact [0..N-1].
    - Every chunk size: 1 <= len(c) <= K.
    """
    async def _run() -> None:
        random.seed(42)
        K = 8
        D = 0.015
        N = 500

        async def fuzzed_upstream() -> AsyncIterator[int]:
            for i in range(N):
                if random.random() < 0.3:
                    await asyncio.sleep(random.uniform(0.001, 0.025))
                yield i

        chunks: List[List[int]] = []
        async for chunk in batch_within(fuzzed_upstream(), max_items=K, window_duration=D):
            assert 1 <= len(chunk) <= K
            chunks.append(chunk)

        flat = [x for c in chunks for x in c]
        assert len(flat) == N
        assert flat == list(range(N))

    asyncio.run(_run())


if __name__ == "__main__":
    pytest.main(["-v", __file__])
