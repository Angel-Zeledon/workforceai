import type { DatasetColumn } from '@/api/endpoints';
import type { TextPrep } from '@/api/textEndpoints';

export type TextStep = 'choose' | 'preparing' | 'train';

export function textStep(p: Pick<TextPrep, 'status'> | null | undefined): TextStep {
  if (p?.status === 'ready') return 'train';
  if (p?.status === 'queued' || p?.status === 'running') return 'preparing';
  return 'choose';
}

export function isPreparingText(p: Pick<TextPrep, 'status'> | null | undefined): boolean {
  return p?.status === 'queued' || p?.status === 'running';
}

/** Columns worth offering as "text to classify": free text first, then the longest strings. */
export function textColumnChoices(columns: readonly DatasetColumn[]): string[] {
  const free = columns.filter((c) => c.kind === 'text');
  return free.map((c) => c.name);
}

/** Columns that can be the label: not the text column, few distinct values, not constant. */
export function labelColumnChoices(columns: readonly DatasetColumn[], textColumn: string, rows: number): string[] {
  return columns
    .filter(
      (c) =>
        c.name !== textColumn &&
        !c.is_constant &&
        c.kind !== 'datetime' &&
        c.unique >= 2 &&
        c.unique <= Math.max(2, Math.min(50, Math.floor(rows / 5))),
    )
    .map((c) => c.name);
}

/** Whole minutes left, only when the job reports a real speed; never invented. */
export function minutesLeftText(p: Pick<TextPrep, 'status' | 'done' | 'total' | 'texts_per_s'> | null | undefined): number | null {
  if (!p || p.status !== 'running') return null;
  const speed = p.texts_per_s;
  if (!speed || speed <= 0 || !Number.isFinite(speed)) return null;
  const left = p.total - p.done;
  return left > 0 ? Math.max(1, Math.ceil(left / speed / 60)) : null;
}

/** The notes the user must see when the data was changed before training. */
export function prepNotes(p: Partial<TextPrep> | null | undefined): {
  key: 'chars' | 'tokens' | 'capped' | 'empty' | 'label' | 'dropped';
  count: number;
}[] {
  if (!p) return [];
  const out: { key: 'chars' | 'tokens' | 'capped' | 'empty' | 'label' | 'dropped'; count: number }[] = [];
  if ((p.chars_truncated ?? 0) > 0) out.push({ key: 'chars', count: p.chars_truncated ?? 0 });
  if ((p.tokens_truncated ?? 0) > 0) out.push({ key: 'tokens', count: p.tokens_truncated ?? 0 });
  if (p.rows_capped) out.push({ key: 'capped', count: p.rows ?? 0 });
  if ((p.skipped_empty ?? 0) > 0) out.push({ key: 'empty', count: p.skipped_empty ?? 0 });
  if ((p.skipped_label ?? 0) > 0) out.push({ key: 'label', count: p.skipped_label ?? 0 });
  if ((p.dropped_classes ?? 0) > 0) out.push({ key: 'dropped', count: p.dropped_classes ?? 0 });
  return out;
}
