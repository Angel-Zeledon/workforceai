import type { EvalCandidate } from '@/api/llmEval';

export const usd = (v: number | null | undefined) =>
  v == null ? '-' : `$${v < 1 ? v.toFixed(4) : v.toFixed(2)}`;

export const pct = (v: number | null | undefined) => (v == null ? '-' : `${(v * 100).toFixed(0)}%`);

/** Rates from the API are already percentages (0-100). */
export const rate = (v: number | null | undefined) => (v == null ? '-' : `${v.toFixed(1)}%`);

export const ACTIVE = ['queued', 'running'];

/** Candidate with the best pass rate (ties: judge mean, then cheaper); null when none was scored. */
export function bestCandidate(cands: EvalCandidate[]): EvalCandidate | null {
  const scored = cands.filter((c) => c.summary && (c.summary.pass_rate ?? c.summary.judge?.mean_score) != null);
  if (scored.length < 2) return null;
  const key = (c: EvalCandidate) => [
    c.summary?.pass_rate ?? -1,
    c.summary?.judge?.mean_score ?? -1,
    -(c.summary?.cost_usd ?? 0),
  ];
  return scored.slice().sort((a, b) => {
    const ka = key(a);
    const kb = key(b);
    for (let i = 0; i < ka.length; i += 1) if (ka[i] !== kb[i]) return (kb[i] ?? 0) - (ka[i] ?? 0);
    return 0;
  })[0]!;
}

export const parseNumber = (v: string): number | null => {
  const n = Number(v);
  return v.trim() !== '' && Number.isFinite(n) ? n : null;
};
