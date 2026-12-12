/**
 * Race-Free BatchWithin State Machine for Async Generators
 */

export interface BatchOptions {
  maxItems: number;         // K
  windowDurationMs: number; // D
}

export async function* batchWithin<T>(
  upstream: AsyncIterable<T>,
  options: BatchOptions
): AsyncGenerator<T[], void, unknown> {
  const { maxItems, windowDurationMs } = options;
  
  let buffer: T[] = [];
  let timerId: NodeJS.Timeout | null = null;
  let windowActive = false;
  
  const outputQueue: T[][] = [];
  let pullResolver: (() => void) | null = null;
  let upstreamDone = false;
  let upstreamError: any = null;

  const pushOutput = (chunk: T[]) => {
    if (chunk.length === 0) return;
    outputQueue.push(chunk);
    if (pullResolver) {
      pullResolver();
      pullResolver = null;
    }
  };

  const clearExistingTimer = () => {
    if (timerId) {
      clearTimeout(timerId);
      timerId = null;
    }
    windowActive = false;
  };

  const startTimer = (onTimeout: () => void) => {
    if (windowActive) return;
    windowActive = true;
    timerId = setTimeout(() => {
      timerId = null;
      windowActive = false;
      onTimeout();
    }, windowDurationMs);
  };

  const upstreamConsumer = async () => {
    try {
      const iterator = upstream[Symbol.asyncIterator]();
      while (true) {
        const { value, done } = await iterator.next();
        if (done) {
          upstreamDone = true;
          break;
        }

        buffer.push(value);

        if (!windowActive) {
          startTimer(() => {
            if (buffer.length > 0) {
              pushOutput(buffer);
              buffer = [];
            }
          });
        }

        if (buffer.length >= maxItems) {
          clearExistingTimer();
          pushOutput(buffer);
          buffer = [];
        }
      }
    } catch (err) {
      upstreamError = err;
    } finally {
      clearExistingTimer();
      if (buffer.length > 0) {
        pushOutput(buffer);
        buffer = [];
      }
      if (pullResolver) {
        pullResolver();
        pullResolver = null;
      }
    }
  };

  const consumerPromise = upstreamConsumer();

  try {
    while (true) {
      while (outputQueue.length > 0) {
        yield outputQueue.shift()!;
      }

      if (upstreamDone && outputQueue.length === 0) {
        break;
      }

      if (upstreamError) {
        throw upstreamError;
      }

      await new Promise<void>((resolve) => {
        pullResolver = resolve;
      });
    }
  } finally {
    clearExistingTimer();
    await consumerPromise.catch(() => {});
  }
}