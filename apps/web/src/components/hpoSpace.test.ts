import { describe, expect, it } from 'vitest';
import type { HpoParam } from '@/api/types';
import { cleanSpace, parseBound, parseChoices, validateSpace } from './hpoSpace';

const f = (over: Partial<HpoParam> = {}): HpoParam => ({ name: 'lr', type: 'float', low: 0.001, high: 1, ...over });
const codes = (space: HpoParam[]) => validateSpace(space).map((e) => `${e.index}:${e.code}`);

describe('validateSpace', () => {
  it('accepts a sound space', () => {
    expect(
      validateSpace([
        f({ log: true }),
        { name: 'depth', type: 'int', low: 1, high: 9 },
        { name: 'kind', type: 'categorical', choices: ['a', 'b'] },
        { name: 'flag', type: 'bool' },
        { name: 'child', type: 'int', low: 1, high: 3, when: { param: 'kind', in: ['a'] } },
      ]),
    ).toEqual([]);
  });
  it('needs a unique non-empty name', () => {
    expect(codes([f({ name: ' ' })])).toEqual(['0:name']);
    expect(codes([f(), f({ name: 'x' }), f({ name: 'lr' })])).toEqual(['2:duplicate']);
  });
  it('needs both bounds as numbers, and From below To', () => {
    expect(codes([f({ low: undefined })])).toEqual(['0:number']);
    expect(codes([f({ high: Number.NaN })])).toEqual(['0:number']);
    expect(codes([f({ low: 2, high: 2 })])).toEqual(['0:order']);
    expect(codes([f({ low: 3, high: 1 })])).toEqual(['0:order']);
  });
  it('needs whole bounds for a whole-number setting', () => {
    expect(codes([{ name: 'd', type: 'int', low: 1.5, high: 9 }])).toEqual(['0:integer']);
  });
  it('log scale needs a positive lower bound', () => {
    expect(codes([f({ low: 0, high: 1, log: true })])).toEqual(['0:log']);
    expect(codes([f({ low: -1, high: 1, log: false })])).toEqual([]);
  });
  it('a choice setting needs two different choices', () => {
    expect(codes([{ name: 'k', type: 'categorical', choices: ['a'] }])).toEqual(['0:choices']);
    expect(codes([{ name: 'k', type: 'categorical', choices: [1, '1'] }])).toEqual(['0:choices']);
    expect(codes([{ name: 'k', type: 'categorical' }])).toEqual(['0:choices']);
  });
  it('a condition must point at an earlier setting', () => {
    const child = { name: 'c', type: 'int' as const, low: 1, high: 2, when: { param: 'k', in: ['a'] } };
    expect(codes([child, { name: 'k', type: 'categorical', choices: ['a', 'b'] }])).toEqual(['0:when']);
    expect(codes([{ name: 'k', type: 'categorical', choices: ['a', 'b'] }, child])).toEqual([]);
  });
});

describe('parsers', () => {
  it('parseChoices keeps numbers as numbers and drops blanks and repeats', () => {
    expect(parseChoices(' a, 2 ,, 0.5, a')).toEqual(['a', 2, 0.5]);
    expect(parseChoices('')).toEqual([]);
  });
  it('parseBound treats an empty or invalid box as not set', () => {
    expect(parseBound('')).toBeUndefined();
    expect(parseBound(' 1e-3 ')).toBe(0.001);
    expect(parseBound('x')).toBeUndefined();
  });
  it('cleanSpace trims names', () => {
    expect(cleanSpace([f({ name: ' lr ' })])[0]?.name).toBe('lr');
  });
});
