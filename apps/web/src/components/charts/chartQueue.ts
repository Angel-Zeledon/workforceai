/**
 * A browser-wide cap on chart requests in flight. A grid of 30 models would
 * otherwise open 30 requests at once, and the API renders each one on demand.
 */
export const MAX_CHART_REQUESTS = 3;

let running = 0;
const waiting: (() => void)[] = [];

function release() {
  running -= 1;
  waiting.shift()?.();
}

/** Runs `job` when fewer than `MAX_CHART_REQUESTS` others are running; waiters go first-come first-served. */
export async function queueChartRequest<T>(job: () => Promise<T>): Promise<T> {
  if (running >= MAX_CHART_REQUESTS) {
    await new Promise<void>((resolve) => waiting.push(resolve));
  }
  running += 1;
  try {
    return await job();
  } finally {
    release();
  }
}

/** Requests running now (for tests). */
export function chartRequestsRunning(): number {
  return running;
}
