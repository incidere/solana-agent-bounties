"""
Unit and property tests for BatchWithinMachine and batch_within async stream combinator.
"""
import asyncio
import unittest
import time
from batch_within import BatchWithinMachine, batch_within

class TestBatchWithinMachine(unittest.TestCase):
    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            BatchWithinMachine(0, 1.0)
        with self.assertRaises(ValueError):
            BatchWithinMachine(5, 0.0)

    def test_basic_k_batching(self):
        machine = BatchWithinMachine(k=3, d=10.0)
        now = time.monotonic()
        
        self.assertIsNone(machine.on_item(1, now))
        self.assertIsNone(machine.on_item(2, now))
        chunk = machine.on_item(3, now)
        self.assertEqual(chunk, [1, 2, 3])

    def test_d_timeout_batching(self):
        machine = BatchWithinMachine(k=5, d=0.1)
        now = 100.0
        
        self.assertIsNone(machine.on_item(1, now))
        self.assertIsNone(machine.on_item(2, now))
        
        # Check timeout before duration D
        self.assertIsNone(machine.check_timeout(now + 0.05))
        
        # Check timeout after duration D
        chunk = machine.check_timeout(now + 0.12)
        self.assertEqual(chunk, [1, 2])

    def test_flush(self):
        machine = BatchWithinMachine(k=5, d=10.0)
        now = time.monotonic()
        machine.on_item(1, now)
        machine.on_item(2, now)
        
        self.assertEqual(machine.flush(), [1, 2])
        self.assertIsNone(machine.flush())


class TestBatchWithinAsync(unittest.IsolatedAsyncioTestCase):
    async def test_async_stream_batching(self):
        async def upstream():
            for i in range(7):
                yield i
                await asyncio.sleep(0.01)

        chunks = []
        async for chunk in batch_within(upstream(), k=3, d=1.0):
            chunks.append(chunk)

        # Expecting chunks of size 3, 3, 1
        self.assertEqual(chunks, [[0, 1, 2], [3, 4, 5], [6]])

    async def test_async_stream_timeout(self):
        async def upstream():
            yield 1
            await asyncio.sleep(0.15)
            yield 2

        chunks = []
        async for chunk in batch_within(upstream(), k=5, d=0.05):
            chunks.append(chunk)

        self.assertIn([1], chunks)
        self.assertIn([2], chunks)


if __name__ == "__main__":
    unittest.main()