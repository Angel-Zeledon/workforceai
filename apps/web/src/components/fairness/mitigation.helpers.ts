/** Pure helpers of the bias-mitigation panel. */

import type { MitigationCandidate, MitigationGroup, MitigationResult } from '@/api/modelBreadth';

/** `"18, 25, 40"` -> `[18, 25, 40]` (sorted, unique); `null` when blank; `'invalid'` when not numbers or more than 11. */
export function parseBins(text: string): number[] | null | 'invalid' {
  const parts = text
    .split(/[;,\s]+/)
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return null;
  const nums = parts.map((p) => Number(p.replace(',', '.')));
  if (nums.some((n) => !Number.isFinite(n)) || nums.length > 11) return 'invalid';
  return [...new Set(nums)].sort((a, b) => a - b);
}

/** Suggested cut points when the column looks like an age. */
export const AGE_BINS = '18, 25, 40, 60';

/** Sensitive-looking columns first (the server already sorts them), age columns get cut points. */
export function defaultColumn(candidates: readonly MitigationCandidate[]): string {
  return candidates.find((c) => c.suggested)?.column ?? candidates[0]?.column ?? '';
}

export interface GroupRow {
  group: string;
  n: number;
  before: MitigationGroup | undefined;
  after: MitigationGroup | undefined;
}

/** Before and after rows lined up by group name. */
export function groupRows(r: Pick<MitigationResult, 'before' | 'after'>): GroupRow[] {
  const names = [...new Set([...r.before.groups, ...r.after.groups].map((g) => g.group))];
  return names.map((group) => {
    const before = r.before.groups.find((g) => g.group === group);
    const after = r.after.groups.find((g) => g.group === group);
    return { group, n: (before ?? after)?.n ?? 0, before, after };
  });
}

/** The gap the chosen goal targets: equal opportunity looks at true-positive rates, the rest at selection rates. */
export function targetGap(r: Pick<MitigationResult, 'criterion' | 'before' | 'after'>): {
  key: 'tpr_gap' | 'selection_gap';
  before: number | null;
  after: number | null;
} {
  const key = r.criterion === 'equal_opportunity' ? 'tpr_gap' : 'selection_gap';
  return { key, before: r.before[key], after: r.after[key] };
}
