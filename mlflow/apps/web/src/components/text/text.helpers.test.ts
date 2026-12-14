import { describe, expect, it } from 'vitest';
import type { DatasetColumn } from '@/api/endpoints';
import { isPreparingText, labelColumnChoices, minutesLeftText, prepNotes, textColumnChoices, textStep } from './text.helpers';

const col = (over: Partial<DatasetColumn>): DatasetColumn => ({
  name: 'c', dtype: 'object', kind: 'categorical', missing: 0, missing_pct: 0, unique: 3, cardinality_pct: 1,
  is_constant: false, is_id_like: false, stats: null, histogram: [], top_values: [], sample_values: [], ...over,
});

describe('text helpers', () => {
  it('offers only free-text columns as the text', () => {
    expect(textColumnChoices([col({ name: 'a', kind: 'text' }), col({ name: 'b' }), col({ name: 'c', kind: 'numeric' })])).toEqual(['a']);
  });
  it('offers short lists of classes as the label, never the text column', () => {
    const cols = [
      col({ name: 'ticket', kind: 'text', unique: 500 }),
      col({ name: 'category', unique: 4 }),
      col({ name: 'id', unique: 500, kind: 'numeric' }),
      col({ name: 'const', unique: 1, is_constant: true }),
      col({ name: 'day', kind: 'datetime', unique: 5 }),
    ];
    expect(labelColumnChoices(cols, 'ticket', 500)).toEqual(['category']);
    expect(labelColumnChoices(cols, 'category', 500)).toEqual([]);
  });
  it('maps the job state to the step', () => {
    expect(textStep(null)).toBe('choose');
    expect(textStep({ status: 'failed' })).toBe('choose');
    expect(textStep({ status: 'queued' })).toBe('preparing');
    expect(textStep({ status: 'running' })).toBe('preparing');
    expect(textStep({ status: 'ready' })).toBe('train');
    expect(isPreparingText({ status: 'running' })).toBe(true);
    expect(isPreparingText(undefined)).toBe(false);
  });
  it('invents no time left without a real speed', () => {
    expect(minutesLeftText({ status: 'running', done: 10, total: 100, texts_per_s: null })).toBeNull();
    expect(minutesLeftText({ status: 'queued', done: 0, total: 100, texts_per_s: 5 })).toBeNull();
    expect(minutesLeftText({ status: 'running', done: 0, total: 600, texts_per_s: 5 })).toBe(2);
    expect(minutesLeftText({ status: 'running', done: 100, total: 100, texts_per_s: 5 })).toBeNull();
  });
  it('lists every change made to the texts', () => {
    expect(prepNotes(null)).toEqual([]);
    expect(prepNotes({ chars_truncated: 2, tokens_truncated: 3, rows_capped: true, rows: 5000, skipped_empty: 1, skipped_label: 4, dropped_classes: 1 }).map((n) => n.key)).toEqual([
      'chars', 'tokens', 'capped', 'empty', 'label', 'dropped',
    ]);
    expect(prepNotes({ chars_truncated: 0 })).toEqual([]);
  });
});
