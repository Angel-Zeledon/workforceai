/**
 * Pure helpers of the scheduled-prediction screens: the wizard draft, the
 * request body it builds, and the one-line description of a timetable.
 */

import type {
  PredFilterOp,
  PredFrequency,
  PredOutput,
  PredSchedule,
  PredScheduleInput,
  PredTimetable,
} from '@/api/types';

export interface Draft {
  name: string;
  dataSourceId: string;
  frequency: PredFrequency;
  hour: number;
  minute: number;
  weekday: number;
  day: number;
  cron: string;
  timezone: string;
  filterOn: boolean;
  filterColumn: string;
  filterOp: PredFilterOp;
  filterValue: string;
  sortColumn: string;
  sortDescending: boolean;
  topN: string;
  columns: string[];
  idColumn: string;
  /** Control group, whole percent (`''` = none). */
  controlPct: string;
  emailOn: boolean;
  userIds: string[];
  webhookOn: boolean;
  linkOn: boolean;
}

/** The browser's time zone name ("Europe/Madrid"), or UTC when it cannot tell. */
export function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}

export function emptyDraft(zone: string = browserZone()): Draft {
  return {
    name: '',
    dataSourceId: '',
    frequency: 'weekly',
    hour: 8,
    minute: 0,
    weekday: 0,
    day: 1,
    cron: '0 8 * * 1',
    timezone: zone,
    filterOn: false,
    filterColumn: '',
    filterOp: '>=',
    filterValue: '',
    sortColumn: '',
    sortDescending: true,
    topN: '',
    columns: [],
    idColumn: '',
    controlPct: '',
    emailOn: false,
    userIds: [],
    webhookOn: false,
    linkOn: false,
  };
}

/** The draft of an existing schedule (editing). */
export function draftFromSchedule(s: PredSchedule): Draft {
  const d = emptyDraft(s.timezone);
  const tt = s.timetable;
  const f = s.output.filters?.[0];
  return {
    ...d,
    name: s.name,
    dataSourceId: s.data_source_id ?? '',
    frequency: tt.frequency,
    hour: tt.hour ?? d.hour,
    minute: tt.minute ?? 0,
    weekday: tt.weekday ?? 0,
    day: tt.day ?? 1,
    cron: tt.cron ?? d.cron,
    filterOn: !!f,
    filterColumn: f?.column ?? '',
    filterOp: f?.op ?? '>=',
    filterValue: f?.value === undefined ? '' : String(f.value),
    sortColumn: s.output.sort?.column ?? '',
    sortDescending: s.output.sort?.descending ?? true,
    topN: s.output.top_n ? String(s.output.top_n) : '',
    columns: s.output.columns ?? [],
    idColumn: s.output.id_columns?.[0] ?? '',
    controlPct: s.output.control_pct ? String(s.output.control_pct) : '',
    emailOn: !!s.delivery.email?.enabled,
    userIds: s.delivery.email?.user_ids ?? [],
    webhookOn: !!s.delivery.webhook?.enabled,
    linkOn: s.link.enabled,
  };
}

export function buildTimetable(d: Draft): PredTimetable {
  if (d.frequency === 'cron') return { frequency: 'cron', cron: d.cron.trim() };
  const base = { frequency: d.frequency, hour: d.hour, minute: d.minute };
  if (d.frequency === 'weekly') return { ...base, weekday: d.weekday };
  if (d.frequency === 'monthly') return { ...base, day: d.day };
  return base;
}

/** Largest control group the server accepts, in percent. */
export const CONTROL_PCT_MAX = 50;

/** Filters that need no value to compare with. */
export const VALUELESS_OPS: ReadonlySet<PredFilterOp> = new Set(['is_empty', 'not_empty']);

export function buildOutput(d: Draft): PredOutput {
  const out: PredOutput = {};
  if (d.filterOn && d.filterColumn) {
    const raw = d.filterValue.trim();
    const num = Number(raw);
    out.filters = [
      VALUELESS_OPS.has(d.filterOp)
        ? { column: d.filterColumn, op: d.filterOp }
        : {
            column: d.filterColumn,
            op: d.filterOp,
            value: raw !== '' && Number.isFinite(num) ? num : raw,
          },
    ];
  }
  if (d.sortColumn) out.sort = { column: d.sortColumn, descending: d.sortDescending };
  const n = Number.parseInt(d.topN, 10);
  if (Number.isFinite(n) && n > 0) out.top_n = n;
  if (d.columns.length) out.columns = d.columns;
  if (d.idColumn) out.id_columns = [d.idColumn];
  const pct = Number.parseInt(d.controlPct, 10);
  if (Number.isFinite(pct) && pct > 0) out.control_pct = Math.min(pct, CONTROL_PCT_MAX);
  return out;
}

export function buildInput(d: Draft): PredScheduleInput {
  return {
    name: d.name.trim(),
    data_source_id: d.dataSourceId,
    timetable: buildTimetable(d),
    timezone: d.timezone,
    output: buildOutput(d),
    delivery: {
      email: { enabled: d.emailOn && d.userIds.length > 0, user_ids: d.emailOn ? d.userIds : [] },
      webhook: { enabled: d.webhookOn },
    },
  };
}

/** Why a step cannot be left yet (`null` = fine). Keys are `wizard.*` messages. */
export type StepIssue = 'name' | 'source' | 'cron' | 'filterValue' | 'recipients' | null;

export function stepIssue(step: 'data' | 'when' | 'filter' | 'delivery' | 'review', d: Draft): StepIssue {
  if (step === 'data') {
    if (!d.name.trim()) return 'name';
    if (!d.dataSourceId) return 'source';
  }
  if (step === 'when' && d.frequency === 'cron' && d.cron.trim().split(/\s+/).length !== 5) {
    return 'cron';
  }
  if (
    step === 'filter' &&
    d.filterOn &&
    (!d.filterColumn || (!VALUELESS_OPS.has(d.filterOp) && d.filterValue.trim() === ''))
  ) {
    return 'filterValue';
  }
  if (step === 'delivery' && d.emailOn && d.userIds.length === 0) return 'recipients';
  return null;
}

export const WIZARD_STEPS = ['data', 'when', 'filter', 'delivery', 'review'] as const;
export type WizardStep = (typeof WIZARD_STEPS)[number];

/** `=IMPORTDATA("<url>")`, the formula a Google Sheet needs. */
export function importDataFormula(url: string): string {
  return `=IMPORTDATA("${url}")`;
}

/** "08:00" for the given hour and minute (no locale: it is the schedule's own clock). */
export function clock(hour: number | undefined, minute: number | undefined): string {
  return `${String(hour ?? 0).padStart(2, '0')}:${String(minute ?? 0).padStart(2, '0')}`;
}

/** The description of a timetable as a translation key plus its parameters. */
export function timetableParts(
  tt: PredTimetable,
  weekdayName: (day: number) => string,
): { key: 'daily' | 'weekly' | 'monthly' | 'cron'; params: Record<string, string | number> } {
  switch (tt.frequency) {
    case 'daily':
      return { key: 'daily', params: { time: clock(tt.hour, tt.minute) } };
    case 'weekly':
      return {
        key: 'weekly',
        params: { day: weekdayName(tt.weekday ?? 0), time: clock(tt.hour, tt.minute) },
      };
    case 'monthly':
      return {
        key: 'monthly',
        params: { dayOfMonth: tt.day ?? 1, time: clock(tt.hour, tt.minute) },
      };
    default:
      return { key: 'cron', params: { cron: tt.cron ?? '' } };
  }
}

/** Column names the prediction adds, first (so they are easy to pick). */
export function orderColumns(columns: string[]): string[] {
  const added = columns.filter((c) => c === 'prediction' || c.startsWith('probability_'));
  return [...added, ...columns.filter((c) => !added.includes(c))];
}

/** Locale-aware weekday name; Monday is 0 like the API. */
export function weekdayLabel(day: number, locale: string): string {
  // 2000-01-03 was a Monday.
  return new Intl.DateTimeFormat(locale, { weekday: 'long', timeZone: 'UTC' }).format(
    new Date(Date.UTC(2000, 0, 3 + day)),
  );
}

/** Whole-hour options 00:00 .. 23:00. */
export const HOURS = Array.from({ length: 24 }, (_, h) => h);

/** A short list of zones to offer, with the browser's own first. */
export function zoneChoices(current: string): string[] {
  const common = [
    'UTC',
    'Europe/Madrid',
    'Europe/London',
    'America/New_York',
    'America/Chicago',
    'America/Los_Angeles',
    'America/Mexico_City',
    'America/Bogota',
    'America/Costa_Rica',
    'America/Argentina/Buenos_Aires',
    'America/Sao_Paulo',
  ];
  return [current, ...common.filter((z) => z !== current)];
}
