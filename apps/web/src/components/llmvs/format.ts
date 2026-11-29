/** USD with enough digits for fractions of a cent (LLM calls cost that little). */
export function formatUsd(usd: number): string {
  if (usd === 0) return '0';
  if (usd >= 1) return usd.toFixed(2);
  if (usd >= 0.01) return usd.toFixed(3);
  return usd.toFixed(5);
}

/** `0.8734` as `87.3%`. */
export function formatPct(v: number | null | undefined): string {
  return v == null ? '-' : `${(v * 100).toFixed(1)}%`;
}

/** Milliseconds: sub-ten keeps a decimal, seconds are shown as seconds. */
export function formatMs(v: number | null | undefined): string {
  if (v == null) return '-';
  if (v >= 1000) return `${(v / 1000).toFixed(1)} s`;
  return `${v < 10 ? v.toFixed(1) : Math.round(v)} ms`;
}
