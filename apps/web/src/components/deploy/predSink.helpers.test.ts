import { describe, expect, it } from 'vitest';
import {
  addExtra,
  destProblem,
  destToBody,
  emptyDestForm,
  emptySinkForm,
  formToBody,
  isWritableKind,
  parseKeys,
  sinkProblem,
} from './predSink.helpers';

describe('sink form', () => {
  it('turns the form into the API body', () => {
    const f = { ...emptySinkForm(), idColumn: ' customer_id ', extra: ['region'], retention: '45' };
    expect(formToBody(f)).toEqual({
      enabled: true,
      sources: ['batch', 'schedule'],
      id_column: 'customer_id',
      extra_columns: ['region'],
      retention_days: 45,
    });
    expect(formToBody(emptySinkForm()).retention_days).toBeNull();
  });

  it('names the first problem', () => {
    expect(sinkProblem({ ...emptySinkForm(), sources: [] }, null)).toBe('sources');
    expect(sinkProblem({ ...emptySinkForm(), idColumn: 'a;b' }, null)).toBe('idColumn');
    expect(sinkProblem({ ...emptySinkForm(), retention: '0' }, null)).toBe('retention');
    expect(sinkProblem({ ...emptySinkForm(), retention: '91' }, 90)).toBe('retentionCap');
    expect(sinkProblem({ ...emptySinkForm(), retention: '90' }, 90)).toBeNull();
  });

  it('adds extra columns without duplicates, bad names or going past ten', () => {
    expect(addExtra([], ' region ')).toEqual(['region']);
    expect(addExtra(['region'], 'region')).toEqual(['region']);
    expect(addExtra([], 'a;b')).toEqual([]);
    const ten = Array.from({ length: 10 }, (_, i) => `c${i}`);
    expect(addExtra(ten, 'more')).toEqual(ten);
  });
});

describe('destination form', () => {
  it('defaults to a merge on prediction_id and sends no keys for append', () => {
    const f = { ...emptyDestForm(), connectionId: 'c1', table: ' public.preds ' };
    expect(destToBody(f)).toEqual({ connection_id: 'c1', target_table: 'public.preds', mode: 'merge', keys: ['prediction_id'], create_table: true });
    expect(destToBody({ ...f, mode: 'append' }).keys).toEqual([]);
  });

  it('validates the connection, table and keys', () => {
    expect(destProblem(emptyDestForm())).toBe('connection');
    expect(destProblem({ ...emptyDestForm(), connectionId: 'c', table: 'a b' })).toBe('table');
    expect(destProblem({ ...emptyDestForm(), connectionId: 'c', table: 's.t', keys: ' ' })).toBe('keys');
    expect(destProblem({ ...emptyDestForm(), connectionId: 'c', table: 's.t' })).toBeNull();
    expect(parseKeys('a, b  a')).toEqual(['a', 'b']);
  });

  it('knows the writable kinds', () => {
    expect(isWritableKind('snowflake')).toBe(true);
    expect(isWritableKind('oracle')).toBe(false);
  });
});
