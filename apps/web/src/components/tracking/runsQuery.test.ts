import { describe, expect, it } from 'vitest';
import type { TrackingSearchRun } from '@/api/tracking';
import {
  buildFilter,
  cellValue,
  columnField,
  discoverKeys,
  groupRuns,
  loadColumns,
  nextSort,
  orderBy,
  quoteKey,
  quoteValue,
  saveColumns,
  DEFAULT_COLUMNS,
} from './runsQuery';

const run = (id: string, over: Partial<TrackingSearchRun> = {}): TrackingSearchRun => ({
  id,
  name: id,
  experiment_id: 'e',
  status: 'succeeded',
  started_at: null,
  finished_at: null,
  duration_ms: null,
  parent_run_id: null,
  created_by: 'u',
  params: {},
  tags: {},
  metrics: {},
  ...over,
});

describe('filter language helpers', () => {
  it('quotes keys that are not plain words', () => {
    expect(quoteKey('loss')).toBe('loss');
    expect(quoteKey('val loss')).toBe('`val loss`');
    expect(quoteKey('system/cpu')).toBe('`system/cpu`');
    expect(quoteKey('we`ird')).toBe('"we`ird"');
    expect(columnField('metrics.val loss')).toBe('metrics.`val loss`');
    expect(columnField('attributes.start_time')).toBe('attributes.start_time');
  });

  it('escapes quotes in values', () => {
    expect(quoteValue("it's")).toBe("'it\\'s'");
  });

  it('joins the pieces with AND and skips empty ones', () => {
    expect(buildFilter({ text: '  ', statuses: [], onlyParents: false })).toBe('');
    expect(buildFilter({ text: 'a = 1', statuses: ['failed'], onlyParents: true, parentId: 'p' })).toBe(
      "a = 1 AND attributes.status = 'failed' AND attributes.parent_run_id IS NULL AND attributes.parent_run_id = 'p'",
    );
    expect(buildFilter({ text: '', statuses: ['a', 'b'], onlyParents: false })).toBe("attributes.status IN ('a', 'b')");
  });

  it('cycles the sort and writes order_by', () => {
    const a = nextSort(null, 'params.lr');
    expect(a).toEqual({ id: 'params.lr', dir: 'asc' });
    expect(orderBy(a)).toEqual(['params.lr ASC']);
    const d = nextSort(a, 'params.lr');
    expect(orderBy(d)).toEqual(['params.lr DESC']);
    expect(nextSort(d, 'params.lr')).toBeNull();
    expect(nextSort(d, 'metrics.loss')).toEqual({ id: 'metrics.loss', dir: 'asc' });
    expect(orderBy(null)).toBeUndefined();
  });
});

describe('columns and groups', () => {
  const runs = [
    run('a', { params: { opt: 'adam' }, metrics: { loss: 0.2, acc: 0.9 }, tags: { team: 'x' } }),
    run('b', { params: { opt: 'adam' }, metrics: { loss: 0.4 } }),
    run('c', { params: { opt: 'sgd' }, metrics: {} }),
    run('d'),
  ];

  it('discovers the keys of the loaded page, sorted', () => {
    expect(discoverKeys(runs)).toEqual({ params: ['opt'], metrics: ['acc', 'loss'], tags: ['team'] });
  });

  it('reads a cell by column id', () => {
    expect(cellValue(runs[0]!, 'metrics.loss')).toBe(0.2);
    expect(cellValue(runs[0]!, 'params.opt')).toBe('adam');
    expect(cellValue(runs[0]!, 'attributes.status')).toBe('succeeded');
    expect(cellValue(runs[0]!, 'attributes.run_name')).toBe('a');
    expect(cellValue(runs[0]!, 'metrics.none')).toBeUndefined();
  });

  it('groups runs by a param with the mean of a metric; runs without the key go last-seen group ""', () => {
    const g = groupRuns(runs, 'params.opt', 'metrics.loss');
    expect(g.map((x) => [x.key, x.runs.length])).toEqual([
      ['adam', 2],
      ['sgd', 1],
      ['', 1],
    ]);
    expect(g[0]!.mean).toBeCloseTo(0.3, 10);
    expect(g[1]!.mean).toBeNull();
    expect(groupRuns(runs, 'params.opt', null)[0]!.mean).toBeNull();
  });

  it('saves and loads the chosen columns, with safe fallbacks', () => {
    localStorage.clear();
    expect(loadColumns('k')).toEqual(DEFAULT_COLUMNS);
    saveColumns('k', ['metrics.loss']);
    expect(loadColumns('k')).toEqual(['metrics.loss']);
    localStorage.setItem('k', '{not json');
    expect(loadColumns('k')).toEqual(DEFAULT_COLUMNS);
    localStorage.setItem('k', JSON.stringify([1, 2]));
    expect(loadColumns('k')).toEqual(DEFAULT_COLUMNS);
  });
});
