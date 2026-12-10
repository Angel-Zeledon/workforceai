import { describe, expect, it } from 'vitest';
import {
  addSpan,
  boxFromDrag,
  canSubmit,
  kappaBand,
  labelColor,
  labelText,
  pct,
  segments,
  shortcutMap,
  spanFromSelection,
  toggleLabel,
} from '@/components/labeling/helpers';

const labels = [
  { name: 'spam', color: null, key: '1' },
  { name: 'ham', color: '#112233', key: 'h' },
];

describe('labeling helpers', () => {
  it('maps shortcut keys to labels and picks colors', () => {
    expect(shortcutMap(labels)).toEqual({ '1': 'spam', h: 'ham' });
    expect(labelColor(labels, 'ham')).toBe('#112233');
    expect(labelColor(labels, 'spam')).toMatch(/^#[0-9a-f]{6}$/);
  });

  it('toggles multi-label answers and keeps them sorted', () => {
    expect(toggleLabel(['b'], 'a')).toEqual(['a', 'b']);
    expect(toggleLabel(['a', 'b'], 'a')).toEqual(['b']);
  });

  it('turns a selection into a trimmed span and refuses overlaps', () => {
    const text = '  Ada Lovelace wrote notes';
    const s = spanFromSelection(text, 0, 14, 'PERSON');
    expect(s).toEqual({ start: 2, end: 14, label: 'PERSON' });
    expect(spanFromSelection(text, 5, 5, 'PERSON')).toBeNull();
    expect(spanFromSelection(text, 14, 2, 'PERSON')).toEqual(s);
    const one = addSpan([], s!);
    expect(addSpan(one, { start: 10, end: 20, label: 'X' })).toEqual(one);
    expect(addSpan(one, { start: 15, end: 20, label: 'X' })).toHaveLength(2);
  });

  it('splits a text into plain and labeled pieces', () => {
    const parts = segments('abcdef', [{ start: 2, end: 4, label: 'X' }]);
    expect(parts.map((p) => p.text)).toEqual(['ab', 'cd', 'ef']);
    expect(parts[1]!.span?.label).toBe('X');
  });

  it('builds boxes from drags inside 0..1 and ignores accidental ones', () => {
    expect(boxFromDrag(0.5, 0.5, 0.2, 0.1, 'cat')).toEqual({ x: 0.2, y: 0.1, w: 0.3, h: 0.4, label: 'cat' });
    expect(boxFromDrag(-1, -1, 2, 2, 'cat')).toEqual({ x: 0, y: 0, w: 1, h: 1, label: 'cat' });
    expect(boxFromDrag(0.2, 0.2, 0.205, 0.5, 'cat')).toBeNull();
  });

  it('knows when an answer can be sent', () => {
    expect(canSubmit('classification', null)).toBe(false);
    expect(canSubmit('classification', 'spam')).toBe(true);
    expect(canSubmit('multilabel', [])).toBe(true);
    expect(canSubmit('spans', null)).toBe(false);
  });

  it('words kappa, percents and answers', () => {
    expect(kappaBand(0.85)).toBe('almost_perfect');
    expect(kappaBand(-0.2)).toBe('poor');
    expect(kappaBand(null)).toBeNull();
    expect(pct(0.5)).toBe('50%');
    expect(pct(null)).toBe('-');
    expect(labelText(['a', 'b'])).toBe('a, b');
    expect(labelText([])).toBe('-');
    expect(labelText([{ start: 0, end: 1, label: 'X' }])).toBe('X');
    expect(labelText('spam')).toBe('spam');
  });
});
