import { describe, expect, it } from 'vitest';
import { parseRows } from './rowsInput';

describe('parseRows', () => {
  it('accepts a list of objects', () => {
    expect(parseRows('[{"a":1},{"a":2}]')).toEqual({ ok: true, rows: [{ a: 1 }, { a: 2 }] });
  });

  it('wraps a single pasted record into one row', () => {
    expect(parseRows('{"a":1}')).toEqual({ ok: true, rows: [{ a: 1 }] });
  });

  it.each([
    ['not json', 'json'],
    ['', 'json'],
    ['5', 'notRows'],
    ['"text"', 'notRows'],
    ['[]', 'empty'],
    ['[1,2]', 'notObjects'],
    ['[{"a":1}, null]', 'notObjects'],
    ['[[1],[2]]', 'notObjects'],
  ])('names the problem with %j', (text, problem) => {
    expect(parseRows(text)).toEqual({ ok: false, problem });
  });
});
