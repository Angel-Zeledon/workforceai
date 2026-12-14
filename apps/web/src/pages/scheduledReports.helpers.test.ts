import { describe, expect, it } from 'vitest';
import type { ReportSchedule } from '@/api/endpoints';
import {
  describeAlert,
  describeTimetable,
  emptyForm,
  formProblem,
  formToAlert,
  formToBody,
  formToSource,
  formToTimetable,
  scheduleToForm,
} from './scheduledReports.helpers';

const t = (key: string, o?: Record<string, unknown>) => `${key}|${JSON.stringify(o ?? {})}`;

function valid() {
  const f = emptyForm('en', 'UTC');
  f.name = 'Revenue';
  f.dataSourceId = 'ds1';
  f.metric = 'revenue';
  f.userIds = ['u1'];
  return f;
}

describe('scheduled report form helpers', () => {
  it('builds a metric source with optional grouping', () => {
    const f = valid();
    expect(formToSource(f)).toEqual({ kind: 'metric', data_source_id: 'ds1', metric: 'revenue' });
    f.groupBy = ' region ';
    expect(formToSource(f)).toMatchObject({ group_by: [{ column: 'region' }] });
  });

  it('prefers a saved turn over a stored plan for question sources', () => {
    const f = valid();
    f.kind = 'query_plan';
    f.turnId = 't1';
    expect(formToSource(f)).toEqual({ kind: 'query_plan', turn_id: 't1' });
    f.turnId = '';
    f.plan = { a: 1 };
    expect(formToSource(f)).toEqual({ kind: 'query_plan', data_source_id: 'ds1', plan: { a: 1 } });
  });

  it('turns the form into an API body: webhook, email and alert only in alert mode', () => {
    const f = valid();
    f.webhook = true;
    expect(formToBody(f)).toMatchObject({
      name: 'Revenue',
      mode: 'report',
      alert: null,
      delivery: { email: { enabled: true, user_ids: ['u1'] }, webhook: { enabled: true } },
    });
    f.mode = 'alert';
    f.alertOp = 'lt';
    f.alertValue = '12.5';
    f.cooldown = '30';
    expect(formToBody(f).alert).toEqual({ op: 'lt', value: 12.5, cooldown_minutes: 30 });
  });

  it('builds timetables for every frequency', () => {
    const f = valid();
    f.frequency = 'weekly';
    f.weekday = '2';
    expect(formToTimetable(f)).toEqual({ frequency: 'weekly', hour: 8, minute: 0, weekday: 2 });
    f.frequency = 'monthly';
    f.day = '15';
    expect(formToTimetable(f)).toMatchObject({ frequency: 'monthly', day: 15 });
    f.frequency = 'interval';
    f.everyMinutes = '90';
    expect(formToTimetable(f)).toEqual({ frequency: 'interval', every_minutes: 90 });
  });

  it('reports the first missing thing', () => {
    const f = emptyForm('es', 'UTC');
    expect(formProblem(f)).toBe('name');
    f.name = 'x';
    expect(formProblem(f)).toBe('source');
    f.dataSourceId = 'ds';
    expect(formProblem(f)).toBe('metric');
    f.metric = 'm';
    expect(formProblem(f)).toBe('delivery');
    f.webhook = true;
    expect(formProblem(f)).toBeNull();
    f.mode = 'alert';
    expect(formProblem(f)).toBe('threshold');
    f.alertValue = '3';
    expect(formProblem(f)).toBeNull();
    f.groupBy = 'region';
    expect(formProblem(f)).toBe('alertGrouped');
  });

  it('refuses an alert without a finite number', () => {
    const f = valid();
    f.mode = 'alert';
    f.alertValue = 'abc';
    expect(formToAlert(f)).toBeNull();
    expect(formProblem(f)).toBe('threshold');
  });

  it('round-trips a schedule into the form', () => {
    const s = {
      name: 'Churn',
      language: 'es',
      timezone: 'Europe/Madrid',
      mode: 'alert',
      alert: { op: 'gte', value: 5, cooldown_minutes: 1440 },
      timetable: { frequency: 'daily', hour: 7, minute: 30 },
      delivery: { email: { enabled: true, user_ids: ['u1', 'u2'] }, webhook: { enabled: true } },
      source: { kind: 'metric', data_source_id: 'ds', metric: 'churn', group_by: [{ column: 'plan' }] },
      source_info: { data_source_id: 'ds' },
    } as unknown as ReportSchedule;
    const f = scheduleToForm(s);
    expect(f).toMatchObject({
      name: 'Churn',
      mode: 'alert',
      alertOp: 'gte',
      alertValue: '5',
      cooldown: '1440',
      frequency: 'daily',
      hour: '7',
      minute: '30',
      webhook: true,
      metric: 'churn',
      groupBy: 'plan',
    });
    expect(f.userIds).toEqual(['u1', 'u2']);
  });

  it('describes timetables and alerts through the translator', () => {
    expect(describeTimetable({ frequency: 'daily', hour: 8, minute: 5 }, t, 'en')).toContain('"time":"08:05"');
    expect(describeTimetable({ frequency: 'interval', every_minutes: 15 }, t, 'en')).toContain('when.interval');
    expect(describeAlert({ op: 'rises_pct', value: 10, cooldown_minutes: 60 }, t)).toContain('alertSentence.rises_pct');
  });
});
