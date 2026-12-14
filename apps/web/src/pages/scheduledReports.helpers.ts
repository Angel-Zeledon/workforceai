/** Pure parts of Settings > Scheduled reports: the form <-> API body, and plain-words summaries. */
import type {
  ReportAlert,
  ReportAlertOp,
  ReportBody,
  ReportFrequency,
  ReportMode,
  ReportSchedule,
  ReportSource,
  ReportTimetable,
} from '@/api/endpoints';

export const ALERT_OPS: ReportAlertOp[] = ['gt', 'gte', 'lt', 'lte', 'rises_pct', 'falls_pct'];
export const FREQUENCIES: ReportFrequency[] = ['daily', 'weekly', 'monthly', 'interval'];

export interface ReportForm {
  name: string;
  kind: 'metric' | 'query_plan' | 'saved_query' | 'dashboard' | 'deployment_kpi';
  deploymentId: string;
  measure: string;
  kpiDays: string;
  dataSourceId: string;
  metric: string;
  groupBy: string;
  turnId: string;
  /** Saved SQL query (kind `saved_query`) or dashboard (kind `dashboard`). */
  queryId: string;
  dashboardId: string;
  /** Kept when editing a saved question: the plan is stored on the schedule. */
  plan: unknown;
  mode: ReportMode;
  alertOp: ReportAlertOp;
  alertValue: string;
  cooldown: string;
  frequency: ReportFrequency;
  hour: string;
  minute: string;
  weekday: string;
  day: string;
  everyMinutes: string;
  timezone: string;
  language: 'en' | 'es';
  userIds: string[];
  webhook: boolean;
}

export function defaultTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}

export function emptyForm(language: 'en' | 'es', timezone: string = defaultTimezone()): ReportForm {
  return {
    name: '',
    kind: 'metric',
    deploymentId: '',
    measure: 'volume',
    kpiDays: '30',
    dataSourceId: '',
    metric: '',
    groupBy: '',
    turnId: '',
    queryId: '',
    dashboardId: '',
    plan: null,
    mode: 'report',
    alertOp: 'gt',
    alertValue: '',
    cooldown: '60',
    frequency: 'weekly',
    hour: '8',
    minute: '0',
    weekday: '0',
    day: '1',
    everyMinutes: '60',
    timezone,
    language,
    userIds: [],
    webhook: false,
  };
}

export function scheduleToForm(s: ReportSchedule): ReportForm {
  const tt = s.timetable;
  const f = emptyForm(s.language, s.timezone);
  f.name = s.name;
  f.mode = s.mode;
  f.userIds = [...s.delivery.email.user_ids];
  f.webhook = s.delivery.webhook.enabled;
  if (tt.frequency !== 'cron') f.frequency = tt.frequency;
  if (tt.hour !== undefined) f.hour = String(tt.hour);
  if (tt.minute !== undefined) f.minute = String(tt.minute);
  if (tt.weekday !== undefined) f.weekday = String(tt.weekday);
  if (tt.day !== undefined) f.day = String(tt.day);
  if (tt.every_minutes !== undefined) f.everyMinutes = String(tt.every_minutes);
  if (s.alert) {
    f.alertOp = s.alert.op;
    f.alertValue = String(s.alert.value);
    f.cooldown = String(s.alert.cooldown_minutes);
  }
  const src = s.source;
  if (src.kind === 'metric') {
    f.kind = 'metric';
    f.dataSourceId = src.data_source_id;
    f.metric = src.metric;
    f.groupBy = src.group_by?.[0]?.column ?? '';
  } else if (src.kind === 'saved_query') {
    f.kind = 'saved_query';
    f.queryId = src.query_id;
  } else if (src.kind === 'dashboard') {
    f.kind = 'dashboard';
    f.dashboardId = src.dashboard_id;
  } else if (src.kind === 'deployment_kpi') {
    f.kind = 'deployment_kpi';
    f.deploymentId = src.deployment_id;
    f.measure = src.measure;
    f.kpiDays = String(src.days ?? 30);
  } else {
    f.kind = 'query_plan';
    f.dataSourceId = src.data_source_id ?? s.source_info.data_source_id ?? '';
    f.plan = src.plan ?? null;
  }
  return f;
}

const int = (v: string, fallback: number): number => {
  const n = Number.parseInt(v, 10);
  return Number.isFinite(n) ? n : fallback;
};

export function formToTimetable(f: ReportForm): ReportTimetable {
  if (f.frequency === 'interval') return { frequency: 'interval', every_minutes: int(f.everyMinutes, 60) };
  const tt: ReportTimetable = { frequency: f.frequency, hour: int(f.hour, 8), minute: int(f.minute, 0) };
  if (f.frequency === 'weekly') tt.weekday = int(f.weekday, 0);
  if (f.frequency === 'monthly') tt.day = int(f.day, 1);
  return tt;
}

export function formToAlert(f: ReportForm): ReportAlert | null {
  if (f.mode !== 'alert' && f.alertValue.trim() === '') return null;
  const value = Number(f.alertValue);
  if (f.alertValue.trim() === '' || !Number.isFinite(value)) return null;
  return { op: f.alertOp, value, cooldown_minutes: int(f.cooldown, 60) };
}

export function formToSource(f: ReportForm): ReportSource {
  if (f.kind === 'deployment_kpi') {
    return { kind: 'deployment_kpi', deployment_id: f.deploymentId, measure: f.measure, days: int(f.kpiDays, 30) };
  }
  if (f.kind === 'metric') {
    const src: ReportSource = { kind: 'metric', data_source_id: f.dataSourceId, metric: f.metric };
    if (f.groupBy.trim()) src.group_by = [{ column: f.groupBy.trim() }];
    return src;
  }
  if (f.kind === 'saved_query') return { kind: 'saved_query', query_id: f.queryId };
  if (f.kind === 'dashboard') return { kind: 'dashboard', dashboard_id: f.dashboardId };
  if (f.turnId) return { kind: 'query_plan', turn_id: f.turnId };
  return { kind: 'query_plan', data_source_id: f.dataSourceId, plan: f.plan };
}

export function formToBody(f: ReportForm): ReportBody {
  return {
    name: f.name.trim(),
    source: formToSource(f),
    timetable: formToTimetable(f),
    timezone: f.timezone.trim() || 'UTC',
    language: f.language,
    mode: f.mode,
    alert: f.mode === 'alert' ? formToAlert(f) : null,
    delivery: {
      email: { enabled: f.userIds.length > 0, user_ids: f.userIds },
      webhook: { enabled: f.webhook },
    },
  };
}

/** Key under `scheduledReports.problems.*` of the first thing missing, or null when the form can be sent. */
export function formProblem(f: ReportForm): string | null {
  if (!f.name.trim()) return 'name';
  if (f.kind === 'saved_query') {
    if (!f.queryId) return 'savedQuery';
  } else if (f.kind === 'dashboard') {
    if (!f.dashboardId) return 'dashboard';
  } else if (f.kind === 'deployment_kpi') {
    const days = Number(f.kpiDays);
    if (!f.deploymentId) return 'deployment';
    if (!f.measure) return 'measure';
    if (!Number.isInteger(days) || days < 1 || days > 365) return 'kpiDays';
    if (f.mode === 'alert' && f.measure === 'drift_status') return 'alertText';
  } else if (!f.dataSourceId) return 'source';
  if (f.kind === 'metric' && !f.metric) return 'metric';
  if (f.kind === 'query_plan' && !f.turnId && !f.plan) return 'question';
  if (f.mode === 'alert' && (f.alertValue.trim() === '' || !Number.isFinite(Number(f.alertValue)))) return 'threshold';
  if (f.mode === 'alert' && f.kind === 'metric' && f.groupBy.trim()) return 'alertGrouped';
  if (f.mode === 'alert' && f.kind === 'dashboard') return 'alertGrouped';
  if (f.userIds.length === 0 && !f.webhook) return 'delivery';
  return null;
}

type Translate = (key: string, options?: Record<string, unknown>) => string;

const pad = (n: number): string => String(n).padStart(2, '0');

export function weekdayName(weekday: number, lang: string): string {
  // 2024-01-01 is a Monday.
  return new Date(2024, 0, 1 + weekday).toLocaleDateString(lang, { weekday: 'long' });
}

/** "Every Monday at 08:00" and friends, in the interface language. */
export function describeTimetable(tt: ReportTimetable, t: Translate, lang: string): string {
  const time = `${pad(tt.hour ?? 0)}:${pad(tt.minute ?? 0)}`;
  switch (tt.frequency) {
    case 'daily':
      return t('scheduledReports.when.daily', { time });
    case 'weekly':
      return t('scheduledReports.when.weekly', { day: weekdayName(tt.weekday ?? 0, lang), time });
    case 'monthly':
      return t('scheduledReports.when.monthly', { day: tt.day ?? 1, time });
    case 'interval':
      return t('scheduledReports.when.interval', { minutes: tt.every_minutes ?? 0 });
    default:
      return t('scheduledReports.when.cron', { cron: tt.cron ?? '' });
  }
}

export function describeAlert(a: ReportAlert, t: Translate): string {
  return t(`scheduledReports.alertSentence.${a.op}`, { value: a.value, cooldown: a.cooldown_minutes });
}
