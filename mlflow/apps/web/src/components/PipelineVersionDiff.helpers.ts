/**
 * Small pure helpers of the version comparison: how a stored value, a metric
 * and a version are written. No React, no translations (callers pass words in).
 */

import type { PipelineDiff } from '@/api/types';

/** A parameter value as one short line. */
export function showValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value === '' ? '""' : value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/** A metric value without float noise: 0.7400000001 -> 0.74. */
export function showMetric(value: number): string {
  return String(Number(value.toFixed(4)));
}

/** Signed difference: +0.03, -0.0125. */
export function showDelta(delta: number): string {
  const text = showMetric(Math.abs(delta));
  if (delta === 0 || text === '0') return '0';
  return `${delta > 0 ? '+' : '-'}${text}`;
}

/** The version label in the selector: "v3 · scaled income" (`version` is already translated, e.g. "v3"). */
export function versionOption(version: string, label: string | null | undefined, max = 40): string {
  const text = (label ?? '').trim();
  if (!text) return version;
  return `${version} · ${text.length > max ? `${text.slice(0, max - 1)}…` : text}`;
}

/** The two versions to compare by default: the selected one and the one before it. */
export function defaultPair(
  versions: readonly { id: string; version: number }[],
  currentId: string,
): { from: string; to: string } | null {
  const sorted = [...versions].sort((a, b) => a.version - b.version);
  const i = sorted.findIndex((v) => v.id === currentId);
  if (i < 0 || sorted.length < 2) return null;
  // The first version has nothing before it: compare it with the next one.
  return i === 0
    ? { from: sorted[0].id, to: sorted[1].id }
    : { from: sorted[i - 1].id, to: sorted[i].id };
}

/** Number of items the comparison lists (for the heading counters). */
export function changeCount(diff: PipelineDiff): number {
  const s = diff.steps.counts;
  const m = diff.models.counts;
  const r = diff.recipes.counts;
  return (
    s.added + s.removed + s.changed +
    r.added + r.removed + r.changed +
    m.added + m.removed + m.changed +
    diff.models.options.length +
    diff.validation.length +
    diff.forecast.length +
    (diff.dataset ? 1 : 0) +
    (diff.target ? 1 : 0) +
    (diff.name ? 1 : 0) +
    (diff.steps.reordered ? 1 : 0)
  );
}
