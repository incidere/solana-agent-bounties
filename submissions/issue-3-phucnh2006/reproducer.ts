/**
 * Reproducer for batchWithin(K, D) Timer Starvation under Backpressure
 * Run with: npx ts-node reproducer.ts
 */

async function* naiveBatchWithin<T>(
  upstream: AsyncIterable<T>,
  K: number,
  D: number
): AsyncGenerator<T[]> {
  let buffer: T[] = [];
  let timer: NodeJS.Timeout | null = null;
  let resolveTimer: (() => void) | null = null;

  const resetTimer = (pushChunk: (chunk: T[]) => void) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      if (buffer.length > 0) {
        pushChunk(buffer);
        buffer = [];
      }
      if (resolveTimer) {
        resolveTimer();
        resolveTimer = null;
      }
    }, D);
  };

  const queue: T[][] = [];
  let consumerResolve: (() => void) | null = null;

  const pushChunk = (chunk: T[]) => {
    queue.push(chunk);
    if (consumerResolve) {
      consumerResolve();
      consumerResolve = null;
    }
  };

  (async () => {
    for await (const item of upstream) {
      buffer.push(item);
      if (!timer) {
        resetTimer(pushChunk);
      }
      if (buffer.length >= K) {
        pushChunk(buffer);
        buffer = [];
        resetTimer(pushChunk);
      }
    }
  })();

  while (true) {
    if (queue.length > 0) {
      yield queue.shift()!;
    } else {
      await new Promise<void>((res) => { consumerResolve = res; });
    }
  }
}

async function* infiniteUpstream() {
  let i = 0;
  while (true) {
    yield i++;
    await new Promise((res) => setTimeout(res, 1));
  }
}

async function runReproducer() {
  console.log("🔥 Running Naive batchWithin Reproducer...");
  const K = 5;
  const D = 50;

  const stream = naiveBatchWithin(infiniteUpstream(), K, D);
  
  let count = 0;
  for await (const batch of stream) {
    console.log(`[Naive] Received batch of size ${batch.length}:`, batch);
    count++;
    await new Promise((res) => setTimeout(res, 200)); // Downstream stall > D
    if (count >= 3) break;
  }
}

runReproducer().catch(console.error);