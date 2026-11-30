/**
 * Wraps an async function so that calls made while one is still running share its result instead of starting
 * another (the boot asks for the same snapshot from two places). Once it settles, the next call starts a new one.
 */
export function singleFlight<T>(fn: () => Promise<T>): () => Promise<T> {
  let running: Promise<T> | null = null;
  return () => {
    if (!running) running = fn().finally(() => { running = null; });
    return running;
  };
}
