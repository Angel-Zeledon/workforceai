import { describe, expect, it } from 'vitest';
import { parseTable, pickColumns } from './tablePaste';

describe('parseTable', () => {
  it('reads CSV with a header and numbers', () => {
    const t = parseTable('x,y\n1,2.5\n2,3\n3,')!;
    expect(t.names).toEqual(['x', 'y']);
    expect(t.rows).toBe(3);
    expect(t.columns.x).toEqual([1, 2, 3]);
    expect(t.columns.y).toEqual([2.5, 3, null]);
  });
  it('reads TSV and semicolons, names headerless columns', () => {
    expect(parseTable('1\t2\n3\t4')!.names).toEqual(['col1', 'col2']);
    expect(parseTable('a;b\n1;2')!.columns.b).toEqual([2]);
  });
  it('keeps text columns and quoted commas', () => {
    const t = parseTable('g,v\n"a,b",1\nc,2')!;
    expect(t.columns.g).toEqual(['a,b', 'c']);
  });
  it('returns null without data and de-duplicates names', () => {
    expect(parseTable('')).toBeNull();
    expect(parseTable('x,y')).toBeNull();
    expect(parseTable('x,x\n1,2')!.names).toEqual(['x', 'x_']);
  });
  it('picks columns by name', () => {
    const t = parseTable('a,b,c\n1,2,3')!;
    expect(Object.keys(pickColumns(t, ['c', 'a']))).toEqual(['c', 'a']);
  });
});
