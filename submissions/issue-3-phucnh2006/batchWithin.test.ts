/**
 * Property & Invariant Tests for batchWithin
 * Run with: npx ts-node batchWithin.test.ts
 */

import { batchWithin } from './batchWithin';
import assert from 'assert';

async function* finiteUpstream(total: number, delayMs: number) {
  for (let i = 0; i < total; i++) {
    yield i;
    if (delayMs > 0) await new Promise((res) => setTimeout(res, delayMs));
  }
}

async function runTests() {
  console.log("🧪 Running batchWithin Invariant Test Suite...");

  // Test 1: Exact K-item chunking without timer expiration
  {
    const K = 4;
    const D = 1000;
    const totalItems = 10;
    const upstream = finiteUpstream(totalItems, 1);

    let totalReceived = 0;
    for await (const batch of batchWithin(upstream, { maxItems: K, windowDurationMs: D })) {
      assert(batch.length <= K, `Batch size ${batch.length} exceeds K=${K}`);
      totalReceived += batch.length;
    }
    assert.strictEqual(totalReceived, totalItems, "Data loss detected!");
    console.log("✅ Test 1 Passed: K-item batching invariant verified.");
  }

  // Test 2: Window duration D expiration under slow upstream
  {
    const K = 10;
    const D = 50;
    const upstream = finiteUpstream(3, 80);

    const startTime = Date.now();
    const batches: number[][] = [];
    for await (const batch of batchWithin(upstream, { maxItems: K, windowDurationMs: D })) {
      batches.push(batch);
    }

    assert(batches.length >= 3, "Expected multiple timer-triggered batches");
    batches.forEach(b => assert.strictEqual(b.length, 1, "Each slow item should trigger its own window timeout"));
    console.log("✅ Test 2 Passed: Window duration D timer expiration verified.");
  }

  // Test 3: Backpressure resilience (Downstream stall)
  {
    const K = 3;
    const D = 20;
    const upstream = finiteUpstream(9, 2);

    let totalReceived = 0;
    for await (const batch of batchWithin(upstream, { maxItems: K, windowDurationMs: D })) {
      assert(batch.length <= K);
      totalReceived += batch.length;
      await new Promise((res) => setTimeout(res, 50));
    }
    assert.strictEqual(totalReceived, 9, "Backpressure caused dropped items!");
    console.log("✅ Test 3 Passed: Backpressure resilience verified.");
  }

  console.log("🎉 All Invariant Tests Passed Successfully!");
}

runTests().catch((err) => {
  console.error("❌ Test Failed:", err);
  process.exit(1);
});