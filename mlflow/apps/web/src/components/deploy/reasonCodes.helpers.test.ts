import { describe, expect, it } from 'vitest';
import type { ReasonEntry } from '@/api/reasonCodes';
import { blankEntry, cleanEntries, nextCode, parseFeatures, patch, tableProblem, unmapped } from './reasonCodes.helpers';

const E = (code: string, features: string[], over: Partial<ReasonEntry> = {}): ReasonEntry => ({
  code,
  features,
  allowed: true,
  text: { en: 'x', es: 'y' },
  ...over,
});

describe('reason code editor helpers', () => {
  it('parses a list of inputs without empties or repeats', () => {
    expect(parseFeatures(' a, b ;a\n c ,, ')).toEqual(['a', 'b', 'c']);
    expect(parseFeatures('')).toEqual([]);
  });

  it('picks the next free code and starts a blank entry with it', () => {
    expect(nextCode([E('R01', ['a']), E('R03', ['b'])])).toBe('R02');
    expect(nextCode([E('r01', ['a'])])).toBe('R02');
    expect(blankEntry([E('R01', ['a'])])).toEqual({ code: 'R02', features: [], allowed: true, text: { en: '', es: '' } });
  });

  it('finds the first problem the server would refuse', () => {
    expect(tableProblem([E('R01', ['a']), E('R02', ['b'])], true)).toBeNull();
    expect(tableProblem([E('R 1', ['a'])], false)).toEqual({ kind: 'code', code: 'R 1' });
    expect(tableProblem([E('R01', ['a']), E('r01', ['b'])], false)).toEqual({ kind: 'duplicateCode', code: 'r01' });
    expect(tableProblem([E('R01', [])], false)).toEqual({ kind: 'noInputs', code: 'R01' });
    expect(tableProblem([E('R01', ['a']), E('R02', ['a'])], false)).toEqual({ kind: 'twice', feature: 'a', code: 'R02' });
    expect(tableProblem([E('R01', ['a'], { text: { en: 'x', es: ' ' } })], false)).toEqual({ kind: 'text', code: 'R01' });
    // A code that may not be given needs no text; but turning it on needs one that may.
    const blocked = E('X01', ['a'], { allowed: false, text: { en: '', es: '' } });
    expect(tableProblem([blocked], false)).toBeNull();
    expect(tableProblem([blocked], true)).toEqual({ kind: 'noneAllowed' });
  });

  it('lists the inputs no code covers and edits one entry at a time', () => {
    expect(unmapped([E('R01', ['a'])], ['a', 'b', 'c'])).toEqual(['b', 'c']);
    const list = [E('R01', ['a'], { generic: true }), E('R02', ['b'])];
    const next = patch(list, 0, { text: { en: 'New', es: 'Nuevo' } });
    expect(next[0].text.en).toBe('New');
    expect(next[0].generic).toBe(false); // a person rewrote it: no longer a suggestion
    expect(next[1]).toBe(list[1]);
    expect(list[0].text.en).toBe('x');
  });

  it('cleans the table before saving', () => {
    const out = cleanEntries([E(' R01 ', ['a'], { text: { en: ' A ', es: ' B ' }, generic: false })]);
    expect(out).toEqual([{ code: 'R01', features: ['a'], allowed: true, text: { en: 'A', es: 'B' } }]);
  });
});
