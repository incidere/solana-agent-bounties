#!/usr/bin/env python3
"""Deterministic reproducer + property tests for t=20 batchWithin(K, D)."""

from __future__ import annotations

import asyncio
import random
import unittest
from typing import AsyncIterator, List

from batch_within import (
    BatchState,
    BatchWithinStateMachine,
    EmittedBatch,
    NaiveBatchWithin,
    VirtualClock,
    batch_within,
)


class TestBatchWithinReproducerAndInvariants(unittest.TestCase):
    def test_reproducer_naive_suffers_timer_starvation_and_empty_chunks(self) -> None:
        naive = NaiveBatchWithin[int](max_items=10, window_duration=1.0)
        empty = naive.on_timer(0.5)
        self.assertIsNotNone(empty)
        assert empty is not None
        self.assertEqual(len(empty.items), 0)

        emitted: List[EmittedBatch[int]] = []
        for i in range(5):
            b = naive.on_item(i, now=i * 0.6)
            if b:
                emitted.append(b)
        b_late = naive.on_timer(now=2.9)
        self.assertEqual(emitted, [])
        self.assertIsNone(b_late)

    def test_state_machine_eliminates_starvation_on_same_scenario(self) -> None:
        sm = BatchWithinStateMachine[int](max_items=10, window_duration=1.0)
        sm.on_item(0, now=0.0)
        sm.on_item(1, now=0.6)
        self.assertEqual(sm.next_deadline, 1.0)

        sm.on_timer(now=1.0)
        batch = sm.pull(now=1.0)
        self.assertIsNotNone(batch)
        assert batch is not None
        self.assertEqual(batch.items, (0, 1))
        self.assertEqual(batch.reason, "window")
        self.assertAlmostEqual(batch.emit_ts - batch.first_item_ts, 1.0, places=9)

    def test_property_250_randomized_streams_with_backpressure(self) -> None:
        for seed in range(250):
            rng = random.Random(seed)
            k = rng.randint(1, 12)
            d = rng.choice([0.05, 0.1, 0.25, 0.5, 1.0])
            n_items = rng.randint(1, 120)

            clock = VirtualClock(0.0)
            sm = BatchWithinStateMachine[int](max_items=k, window_duration=d)
            emitted: List[EmittedBatch[int]] = []
            idx = 0
            next_arrival = rng.uniform(0.0, d * 1.5)
            consumer_free_at = 0.0

            while sm.state is not BatchState.CLOSED:
                if sm.has_ready_batch:
                    if clock.now() < consumer_free_at:
                        clock.advance_to(consumer_free_at)
                    b = sm.pull(clock.now())
                    self.assertIsNotNone(b)
                    assert b is not None
                    emitted.append(b)
                    consumer_free_at = clock.now() + rng.uniform(0.0, d * 2.5)
                    continue

                deadline = sm.next_deadline
                has_more = idx < n_items

                if not has_more:
                    sm.on_eof(clock.now())
                    continue

                if deadline is not None and deadline <= next_arrival:
                    clock.advance_to(max(clock.now(), deadline))
                    sm.on_timer(clock.now())
                else:
                    clock.advance_to(max(clock.now(), next_arrival))
                    if sm.next_deadline is not None and clock.now() >= sm.next_deadline:
                        sm.on_timer(clock.now())
                    else:
                        sm.on_item(idx, clock.now())
                        idx += 1
                        gap = rng.uniform(0.0, d * 0.2) if rng.random() < 0.7 else rng.uniform(d * 0.5, d * 2.0)
                        next_arrival = clock.now() + gap

            flattened = [x for b in emitted for x in b.items]
            self.assertEqual(flattened, list(range(n_items)), f"seed={seed}: lossless order")
            for bi, b in enumerate(emitted):
                self.assertGreaterEqual(len(b.items), 1, f"seed={seed}: never empty")
                self.assertLessEqual(len(b.items), k, f"seed={seed}: never > K")
                if b.reason == "size":
                    self.assertEqual(len(b.items), k)
                elif b.reason == "window":
                    self.assertGreaterEqual(b.emit_ts - b.first_item_ts + 1e-12, d)
                elif b.reason == "eof":
                    self.assertEqual(bi, len(emitted) - 1)
                else:
                    self.fail(f"unexpected reason {b.reason}")

    def test_asyncio_infinite_upstream_under_slow_consumer_backpressure(self) -> None:
        async def run() -> None:
            produced = 0

            async def infinite_fast_upstream() -> AsyncIterator[int]:
                nonlocal produced
                while True:
                    yield produced
                    produced += 1
                    await asyncio.sleep(0.002)

            batches: List[EmittedBatch[int]] = []
            async for batch in batch_within(infinite_fast_upstream(), max_items=5, window_duration=0.03):
                batches.append(batch)
                await asyncio.sleep(0.04)
                if len(batches) >= 6:
                    break

            self.assertEqual(len(batches), 6)
            seen: List[int] = []
            for b in batches:
                self.assertTrue(1 <= len(b.items) <= 5)
                seen.extend(b.items)
            self.assertEqual(seen, list(range(len(seen))))
            self.assertLessEqual(produced - len(seen), 2)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
