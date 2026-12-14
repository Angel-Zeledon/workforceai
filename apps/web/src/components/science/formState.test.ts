import { describe, expect, it } from 'vitest';
import type { ScienceTool, ToolParam } from '@/api/science';
import { formFromParams, initialForm, paramsFromForm } from './formState';

const b = (s: string) => ({ en: s, es: s });
const P = (o: Partial<ToolParam> & Pick<ToolParam, 'name' | 'kind'>): ToolParam => ({ label: b(o.name), help: b('h'), ...o });
const tool = (params: ToolParam[]): ScienceTool => ({ id: 't.x', area: 't', title: b('T'), summary: b('S'), params, example: {} });

describe('paramsFromForm', () => {
  it('converts numbers, choices and flags; leaves optional empties out', () => {
    const t = tool([
      P({ name: 'alpha', kind: 'number', default: 0.05, min: 0, max: 1 }),
      P({ name: 'n', kind: 'integer' }),
      P({ name: 'alt', kind: 'choice', choices: [{ value: 'two', label: b('two') }, { value: 2, label: b('2') }] }),
      P({ name: 'flag', kind: 'bool', default: true }),
    ]);
    const f = initialForm(t);
    f.alt = '2';
    const { params, errors } = paramsFromForm(t, f);
    expect(errors).toEqual({});
    expect(params).toEqual({ alpha: 0.05, alt: 2, flag: true });
  });

  it('reports required, range, integer and json problems', () => {
    const t = tool([
      P({ name: 'a', kind: 'number', required: true }),
      P({ name: 'b', kind: 'number', max: 1 }),
      P({ name: 'c', kind: 'integer' }),
      P({ name: 'd', kind: 'json' }),
    ]);
    const { errors } = paramsFromForm(t, { a: '', b: '5', c: '1.5', d: '{oops' });
    expect(errors.a?.key).toBe('required');
    expect(errors.b).toEqual({ key: 'tooBig', max: 1 });
    expect(errors.c?.key).toBe('notInteger');
    expect(errors.d?.key).toBe('badJson');
  });

  it('builds a pasted table, a dataset table and column picks', () => {
    const t = tool([P({ name: 'data', kind: 'table', required: true }), P({ name: 'cols', kind: 'column', table_param: 'data', multi: true })]);
    const f = initialForm(t);
    f.data = { mode: 'paste', text: 'x,y\n1,2\n3,4', datasetId: '', select: [] };
    f.cols = ['x'];
    expect(paramsFromForm(t, f).params).toEqual({ data: { columns: { x: [1, 3], y: [2, 4] } }, cols: ['x'] });
    f.data = { mode: 'dataset', text: '', datasetId: 'ds1', select: ['x'] };
    expect(paramsFromForm(t, f).params.data).toEqual({ dataset_id: 'ds1', select: ['x'] });
  });

  it('round-trips params through the form', () => {
    const t = tool([P({ name: 'n', kind: 'number' }), P({ name: 'v', kind: 'numbers' }), P({ name: 'k', kind: 'json' })]);
    const params = { n: 3, v: [1, 2, 3], k: { a: 1 } };
    const back = paramsFromForm(t, formFromParams(t, params)).params;
    expect(back.n).toBe(3);
    expect(back.v).toBe('1, 2, 3');
    expect(back.k).toEqual({ a: 1 });
  });
});
