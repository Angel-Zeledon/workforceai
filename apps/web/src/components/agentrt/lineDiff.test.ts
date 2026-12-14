import { describe, expect, it } from 'vitest';
import { diffStats, lineDiff, prettySpec } from './lineDiff';

describe('lineDiff', () => {
  it('marks nothing when both sides are equal', () => {
    const d = lineDiff('a\nb\nc', 'a\nb\nc');
    expect(d.every((l) => l.op === 'same')).toBe(true);
    expect(d.map((l) => l.newNo)).toEqual([1, 2, 3]);
  });

  it('finds one changed line in the middle', () => {
    const d = lineDiff('a\nb\nc', 'a\nB\nc');
    expect(d.map((l) => `${l.op}:${l.text}`)).toEqual(['same:a', 'del:b', 'add:B', 'same:c']);
    expect(diffStats(d)).toEqual({ added: 1, removed: 1 });
  });

  it('handles insertions and deletions with line numbers', () => {
    const d = lineDiff('x\ny\nz', 'x\nnew\ny');
    expect(d.map((l) => `${l.op}:${l.text}`)).toEqual(['same:x', 'add:new', 'same:y', 'del:z']);
    const added = d.find((l) => l.op === 'add')!;
    expect(added.newNo).toBe(2);
    expect(added.oldNo).toBeUndefined();
    const removed = d.find((l) => l.op === 'del')!;
    expect(removed.oldNo).toBe(3);
  });

  it('diffs from and to empty text', () => {
    expect(lineDiff('', 'a\nb').map((l) => l.op)).toEqual(['add', 'add']);
    expect(lineDiff('a', '').map((l) => l.op)).toEqual(['del']);
    expect(lineDiff('', '')).toEqual([]);
  });

  it('keeps the longest common subsequence', () => {
    const d = lineDiff('a\nb\nc\nd\ne', 'b\nc\nx\ne');
    expect(d.filter((l) => l.op === 'same').map((l) => l.text)).toEqual(['b', 'c', 'e']);
    expect(diffStats(d)).toEqual({ added: 1, removed: 2 });
  });

  it('pretty-prints specs with sorted keys so key order does not show as a change', () => {
    const a = prettySpec({ tools: ['x'], instructions: 'hi' });
    const b = prettySpec({ instructions: 'hi', tools: ['x'] });
    expect(a).toBe(b);
    expect(diffStats(lineDiff(a, prettySpec({ instructions: 'hello', tools: ['x'] })))).toEqual({ added: 1, removed: 1 });
  });
});
