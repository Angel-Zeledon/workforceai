/** Shared bits of the Serving tab: field styles, number formatting, status tones. */
import type { ChipTone } from '@/components/deploy/StatusChip';
import type {
  AsyncPredictionStatus,
  RolloutState,
  ServingRuntimeStatus,
  SloState,
  StreamState,
} from '@/api/types';

export const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 disabled:opacity-60 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
export const NUM_INPUT = `${INPUT} sm:w-32`;
export const LABEL = 'text-[12px] font-medium text-ink-600 dark:text-ink-300';
export const HINT = 'text-[12px] text-ink-500';
export const TH = 'px-3 py-2 text-left text-[11.5px] font-medium text-ink-500';
export const TD = 'px-3 py-2 align-top text-[13px] text-ink-800 dark:text-ink-100';

export const fmtMs = (v: number | null | undefined): string =>
  v == null ? '-' : `${v < 10 ? v.toFixed(1) : Math.round(v)} ms`;

export const fmtPct = (v: number | null | undefined): string =>
  v == null ? '-' : `${(v * 100).toFixed(v === 0 || v === 1 ? 0 : 1)}%`;

/** A number field's text as a number, or `null` when empty / not a number. */
export function numOrNull(text: string): number | null {
  const s = text.trim();
  if (s === '') return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

/** "10, 25, 50" -> [10, 25, 50]; `null` when any part is not a whole number. */
export function parseSteps(text: string): number[] | null {
  const parts = text
    .split(/[,\s]+/)
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return null;
  const out: number[] = [];
  for (const p of parts) {
    const n = Number(p);
    if (!Number.isInteger(n)) return null;
    out.push(n);
  }
  return out;
}

export const runtimeTone: Record<ServingRuntimeStatus, ChipTone> = {
  ready: 'success',
  starting: 'accent',
  unknown: 'neutral',
  unreachable: 'danger',
  stopped: 'warn',
};

export const sloTone: Record<SloState, ChipTone> = {
  ok: 'success',
  breach: 'danger',
  no_data: 'neutral',
  off: 'neutral',
};

export const rolloutTone: Record<RolloutState, ChipTone> = {
  running: 'accent',
  verifying: 'accent',
  paused: 'warn',
  completed: 'success',
  rolled_back: 'danger',
  cancelled: 'neutral',
};

export const asyncTone: Record<AsyncPredictionStatus, ChipTone> = {
  queued: 'neutral',
  running: 'accent',
  succeeded: 'success',
  failed: 'danger',
  expired: 'warn',
};

export const streamTone: Record<StreamState, ChipTone> = {
  running: 'success',
  stopped: 'neutral',
  error: 'danger',
};

export const ACTIVE_ROLLOUT_STATES: ReadonlySet<RolloutState> = new Set([
  'running',
  'paused',
  'verifying',
]);

/** Shell-safe JSON inside single quotes. */
function shellJson(body: unknown): string {
  return JSON.stringify(body, null, 2).split("'").join("'\\''");
}

export function asyncCurl(url: string, rows: Record<string, unknown>[]): string {
  const body = { rows, callback_url: 'https://example.com/your-callback' };
  return [
    `curl -X POST '${url}' \\`,
    `  -H 'X-API-Key: YOUR_API_KEY' \\`,
    `  -H 'Content-Type: application/json' \\`,
    `  -d '${shellJson(body)}'`,
  ].join('\n');
}
