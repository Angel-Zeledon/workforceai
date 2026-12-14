/** Spec for a "retrain" schedule: re-run the selected experiment's comparison
 *  plan on that experiment's own data source (never a built-in sample). */
export function buildRetrainSpec(experiment: {
  data_source_id: string | null;
}): Record<string, unknown> {
  const spec: Record<string, unknown> = { plan: "compare" };
  if (experiment.data_source_id)
    spec.data_source_id = experiment.data_source_id;
  return spec;
}

export type IntervalUnit = 'minutes' | 'hours' | 'days';

export const INTERVAL_UNITS: readonly IntervalUnit[] = ['minutes', 'hours', 'days'];

const UNIT_SECONDS: Record<IntervalUnit, number> = { minutes: 60, hours: 3600, days: 86400 };

/** Seconds in `value` units (the API takes seconds; the form takes "6 hours"). */
export function intervalToSeconds(value: number, unit: IntervalUnit): number {
  return Math.round(value * UNIT_SECONDS[unit]);
}

/** Largest unit that divides `seconds` exactly, or `null` for e.g. 90 s. */
export function secondsToInterval(seconds: number): { value: number; unit: IntervalUnit } | null {
  for (const unit of ['days', 'hours', 'minutes'] as const) {
    if (seconds >= UNIT_SECONDS[unit] && seconds % UNIT_SECONDS[unit] === 0) {
      return { value: seconds / UNIT_SECONDS[unit], unit };
    }
  }
  return null;
}

/** The API refuses intervals under 30 s; the form's smallest unit is a minute. */
export const MIN_INTERVAL_SECONDS = 60;

export type CronSummary =
  | { kind: 'everyMinute' }
  | { kind: 'everyMinutes'; count: number }
  | { kind: 'hourly'; minute: number }
  | { kind: 'everyHours'; count: number; minute: number }
  | { kind: 'daily'; hour: number; minute: number }
  | { kind: 'weekly'; weekday: number; hour: number; minute: number }
  | { kind: 'monthly'; day: number; hour: number; minute: number };

const num = (s: string, min: number, max: number): number | null =>
  /^\d{1,2}$/.test(s) && Number(s) >= min && Number(s) <= max ? Number(s) : null;

/**
 * Plain-language shape of a crontab expression, or `null` when it is not one
 * of the common patterns (the page then shows the raw expression). `weekday`
 * is 0-6 with 0 = Sunday. Times are UTC.
 */
export function summarizeCron(cron: string): CronSummary | null {
  const f = cron.trim().split(/\s+/);
  if (f.length !== 5) return null;
  const [min, hour, dom, month, dow] = f;
  if (month !== '*') return null;
  const step = (s: string) => {
    const m = /^\*\/(\d{1,2})$/.exec(s);
    return m && Number(m[1]) > 0 ? Number(m[1]) : null;
  };
  if (min === '*' && hour === '*' && dom === '*' && dow === '*') return { kind: 'everyMinute' };
  if (hour === '*' && dom === '*' && dow === '*') {
    const n = step(min);
    if (n !== null) return { kind: 'everyMinutes', count: n };
    const m = num(min, 0, 59);
    return m === null ? null : { kind: 'hourly', minute: m };
  }
  const m = num(min, 0, 59);
  if (m === null) return null;
  if (dom === '*' && dow === '*') {
    const n = step(hour);
    if (n !== null) return { kind: 'everyHours', count: n, minute: m };
  }
  const h = num(hour, 0, 23);
  if (h === null) return null;
  if (dom === '*' && dow === '*') return { kind: 'daily', hour: h, minute: m };
  if (dom === '*') {
    const d = num(dow, 0, 7);
    return d === null ? null : { kind: 'weekly', weekday: d % 7, hour: h, minute: m };
  }
  if (dow === '*') {
    const d = num(dom, 1, 31);
    return d === null ? null : { kind: 'monthly', day: d, hour: h, minute: m };
  }
  return null;
}
