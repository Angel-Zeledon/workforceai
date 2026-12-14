/**
 * A browser-wide cap on chart requests in flight. A grid of 30 models would
 * otherwise open 30 requests at once, and the API renders each one on demand.
 */
/** Matches the API's per-user render limit (`plot_render_per_user`), so no request is turned away as busy. */
export const MAX_CHART_REQUESTS = 2;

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

/** The API answers 503 when its renderer is busy: worth trying again shortly. */
export function isRendererBusy(err: unknown): boolean {
  return (err as { response?: { status?: number } } | null)?.response?.status === 503;
}

/** Wait before retry `attempt` (0-based): 1 s, 2 s, 4 s, ... up to 8 s, with +-50% jitter. */
export function backoffDelayMs(attempt: number, random: () => number = Math.random): number {
  return Math.min(8000, 1000 * 2 ** attempt) * (0.5 + random());
}

export const MAX_BUSY_RETRIES = 8;

/**
 * `queueChartRequest` that, when the renderer is busy, waits (outside the
 * queue, so other charts go on) and tries again with a jittered back-off.
 */
export async function fetchChart<T>(
  job: () => Promise<T>,
  sleep: (ms: number) => Promise<void> = (ms) => new Promise((r) => setTimeout(r, ms)),
): Promise<T> {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await queueChartRequest(job);
    } catch (err) {
      if (!isRendererBusy(err) || attempt >= MAX_BUSY_RETRIES) throw err;
      await sleep(backoffDelayMs(attempt));
    }
  }
}
