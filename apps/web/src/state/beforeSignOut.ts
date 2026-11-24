/**
 * Work that must reach the server before the session ends (pipeline drafts and
 * places): signing out wipes the browser's copy.
 */
type Flush = () => Promise<unknown>;

const flushes = new Set<Flush>();
/** Signing out never waits longer than this. */
const MAX_WAIT_MS = 3000;

/** Registers a flush; returns how to remove it. */
export function beforeSignOut(flush: Flush): () => void {
  flushes.add(flush);
  return () => {
    flushes.delete(flush);
  };
}

export async function runBeforeSignOut(): Promise<void> {
  if (flushes.size === 0) return;
  await Promise.race([
    Promise.allSettled([...flushes].map((f) => f())),
    new Promise((r) => setTimeout(r, MAX_WAIT_MS)),
  ]);
}
