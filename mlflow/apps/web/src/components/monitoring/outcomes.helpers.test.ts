import { describe, expect, it } from 'vitest';
import { chunks, parseOutcomes } from './outcomes.helpers';

describe('parseOutcomes', () => {
  it('finds the id and value columns by name and keeps a valid date', () => {
    const r = parseOutcomes('value,customer_id,observed_at\nyes,c1,2026-11-01\nno,c2,not a date\n');
    expect(r.error).toBeNull();
    expect(r.items).toEqual([
      { id: 'c1', value: 'yes', observed_at: new Date('2026-11-01').toISOString() },
      { id: 'c2', value: 'no' },
    ]);
  });
  it('falls back to the first two columns, semicolons and quotes', () => {
    const r = parseOutcomes('\uFEFFcliente;estado\n"a;1";si\nb;\n');
    expect(r.items).toEqual([{ id: 'a;1', value: 'si' }]);
  });
  it('reports files it cannot use', () => {
    expect(parseOutcomes('id,value\n').error).toBe('empty');
    expect(parseOutcomes('id\nc1\n').error).toBe('noColumns');
  });
});

describe('chunks', () => {
  it('cuts a list into parts the API accepts', () => {
    expect(chunks([1, 2, 3, 4, 5], 2)).toEqual([[1, 2], [3, 4], [5]]);
    expect(chunks([], 3)).toEqual([]);
  });
});
