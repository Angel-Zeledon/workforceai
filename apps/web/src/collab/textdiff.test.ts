import { describe, expect, it } from 'vitest';
import { applySplice, diffText, rebaseSplice } from './textdiff';

describe('diffText', () => {
  it('finds the smallest middle span', () => {
    expect(diffText('hello world', 'hello brave world')).toEqual({ start: 6, end: 6, text: 'brave ' });
    expect(diffText('abcdef', 'abXef')).toEqual({ start: 2, end: 4, text: 'X' });
    expect(diffText('same', 'same')).toBeNull();
    expect(diffText('', 'x')).toEqual({ start: 0, end: 0, text: 'x' });
    expect(diffText('x', '')).toEqual({ start: 0, end: 1, text: '' });
  });

  it('reproduces the new text for random pairs', () => {
    let seed = 7;
    const rnd = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
    const word = () => Array.from({ length: Math.floor(rnd() * 12) }, () => 'abc \n😀é'[Math.floor(rnd() * 8)]).join('');
    for (let i = 0; i < 300; i++) {
      const a = word();
      const b = rnd() < 0.5 ? word() : a.slice(0, 3) + word() + a.slice(5);
      const sp = diffText(a, b);
      expect(applySplice(a, sp ?? { start: 0, end: 0, text: '' })).toBe(b);
    }
  });

  it('never cuts a surrogate pair in half', () => {
    const a = 'a😀b';
    const b = 'a😃b';
    const sp = diffText(a, b)!;
    expect(applySplice(a, sp)).toBe(b);
    expect(sp.text).toBe('😃');
    expect(a.slice(sp.start, sp.end)).toBe('😀');
  });
});

describe('rebaseSplice', () => {
  it('leaves a change before the remote one alone and shifts one after it', () => {
    const remote = { start: 10, end: 12, text: 'XXXX' }; // +2 characters
    expect(rebaseSplice({ start: 2, end: 4, text: 'a' }, remote)).toEqual({ start: 2, end: 4, text: 'a' });
    expect(rebaseSplice({ start: 20, end: 21, text: 'b' }, remote)).toEqual({ start: 22, end: 23, text: 'b' });
  });

  it('keeps both edits when they do not touch', () => {
    const base = 'aaaa bbbb cccc';
    const mine = { start: 0, end: 4, text: 'AAAA' };
    const theirs = { start: 10, end: 14, text: 'CC' };
    const merged = applySplice(applySplice(base, theirs), rebaseSplice(mine, theirs));
    expect(merged).toBe('AAAA bbbb CC');
  });

  it('stays inside the text when the spans overlap', () => {
    const sp = rebaseSplice({ start: 3, end: 8, text: 'zz' }, { start: 4, end: 6, text: 'q' });
    expect(sp.start).toBeGreaterThanOrEqual(4);
    expect(sp.end).toBeGreaterThanOrEqual(sp.start);
  });
});
