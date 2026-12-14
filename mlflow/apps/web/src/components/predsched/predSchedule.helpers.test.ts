import { describe, expect, it } from 'vitest';
import {
  buildInput,
  buildOutput,
  buildTimetable,
  clock,
  draftFromSchedule,
  emptyDraft,
  importDataFormula,
  orderColumns,
  stepIssue,
  timetableParts,
} from './predSchedule.helpers';
import type { PredSchedule } from '@/api/types';

describe('predSchedule helpers', () => {
  it('builds the timetable of each frequency', () => {
    const d = emptyDraft('Europe/Madrid');
    expect(buildTimetable(d)).toEqual({ frequency: 'weekly', hour: 8, minute: 0, weekday: 0 });
    expect(buildTimetable({ ...d, frequency: 'daily' })).toEqual({
      frequency: 'daily',
      hour: 8,
      minute: 0,
    });
    expect(buildTimetable({ ...d, frequency: 'monthly', day: 15 })).toEqual({
      frequency: 'monthly',
      hour: 8,
      minute: 0,
      day: 15,
    });
    expect(buildTimetable({ ...d, frequency: 'cron', cron: ' 0 6 * * 1 ' })).toEqual({
      frequency: 'cron',
      cron: '0 6 * * 1',
    });
  });

  it('builds the output spec with a numeric filter value, sort, top N and id column', () => {
    const d = {
      ...emptyDraft(),
      filterOn: true,
      filterColumn: 'probability_churn',
      filterOp: '>=' as const,
      filterValue: '0.7',
      sortColumn: 'probability_churn',
      topN: '100',
      columns: ['customer_id', 'prediction'],
      idColumn: 'customer_id',
    };
    expect(buildOutput(d)).toEqual({
      filters: [{ column: 'probability_churn', op: '>=', value: 0.7 }],
      sort: { column: 'probability_churn', descending: true },
      top_n: 100,
      columns: ['customer_id', 'prediction'],
      id_columns: ['customer_id'],
    });
    expect(buildOutput({ ...emptyDraft() })).toEqual({});
    // Control group: whole percent, capped at 50, left out when empty or 0.
    expect(buildOutput({ ...d, controlPct: '10' }).control_pct).toBe(10);
    expect(buildOutput({ ...d, controlPct: '80' }).control_pct).toBe(50);
    expect(buildOutput({ ...d, controlPct: '0' })).not.toHaveProperty('control_pct');
    expect(
      buildOutput({ ...d, filterOp: 'contains', filterValue: 'Madrid', filterColumn: 'city' }).filters,
    ).toEqual([{ column: 'city', op: 'contains', value: 'Madrid' }]);
    expect(buildOutput({ ...d, filterOp: 'is_empty' }).filters).toEqual([
      { column: 'probability_churn', op: 'is_empty' },
    ]);
  });

  it('only emails when someone is chosen', () => {
    const d = { ...emptyDraft(), name: 'x', dataSourceId: 's', emailOn: true, userIds: [] };
    expect(buildInput(d).delivery.email).toEqual({ enabled: false, user_ids: [] });
    expect(buildInput({ ...d, userIds: ['u1'] }).delivery.email).toEqual({
      enabled: true,
      user_ids: ['u1'],
    });
  });

  it('blocks a step until it is complete', () => {
    const d = emptyDraft();
    expect(stepIssue('data', d)).toBe('name');
    expect(stepIssue('data', { ...d, name: 'n' })).toBe('source');
    expect(stepIssue('data', { ...d, name: 'n', dataSourceId: 's' })).toBeNull();
    expect(stepIssue('when', { ...d, frequency: 'cron', cron: 'nope' })).toBe('cron');
    expect(stepIssue('filter', { ...d, filterOn: true })).toBe('filterValue');
    expect(
      stepIssue('filter', { ...d, filterOn: true, filterColumn: 'a', filterValue: '1' }),
    ).toBeNull();
    expect(stepIssue('delivery', { ...d, emailOn: true })).toBe('recipients');
  });

  it('describes timetables and formats the sheet formula', () => {
    expect(clock(8, 5)).toBe('08:05');
    expect(
      timetableParts({ frequency: 'weekly', weekday: 0, hour: 8, minute: 0 }, () => 'Monday'),
    ).toEqual({ key: 'weekly', params: { day: 'Monday', time: '08:00' } });
    expect(importDataFormula('https://x.test/p/abc.csv')).toBe(
      '=IMPORTDATA("https://x.test/p/abc.csv")',
    );
    expect(orderColumns(['id', 'age', 'prediction', 'probability_1'])).toEqual([
      'prediction',
      'probability_1',
      'id',
      'age',
    ]);
  });

  it('turns a saved schedule back into a draft', () => {
    const s = {
      name: 'n',
      data_source_id: 'ds',
      timezone: 'UTC',
      timetable: { frequency: 'monthly', day: 3, hour: 6, minute: 0 },
      output: {
        filters: [{ column: 'p', op: '>', value: 0.2 }],
        top_n: 5,
        id_columns: ['id'],
      },
      delivery: { email: { enabled: true, user_ids: ['u'] }, webhook: { enabled: true } },
      link: { enabled: true, created_at: null, rotated_at: null },
    } as unknown as PredSchedule;
    expect(draftFromSchedule(s)).toMatchObject({
      frequency: 'monthly',
      day: 3,
      filterOn: true,
      filterValue: '0.2',
      topN: '5',
      idColumn: 'id',
      emailOn: true,
      webhookOn: true,
      linkOn: true,
    });
  });
});
