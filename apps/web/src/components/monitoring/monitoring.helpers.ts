/** Shared helpers for the drift-alert and retraining panels. */

import type { TFunction } from 'i18next';
import type { SelectOption } from '@/components/ui/Select';
import {
  formatDateTime as formatDateTimeLocale,
  formatDecimal,
  formatFixed,
  formatPercent,
} from '@/i18n/format';

const MINUTE = 60;
const HOUR = 3600;
const DAY = 86400;

type MonitoringT = TFunction<'monitoring'>;

/** A schedule preset: interval value plus its label key (ns `monitoring`). */
export interface FrequencyPreset {
  value: string;
  key:
    | 'frequency.everyHour'
    | 'frequency.every6Hours'
    | 'frequency.daily'
    | 'frequency.weekly'
    | 'frequency.every2Weeks'
    | 'frequency.every30Days';
}

export const DRIFT_FREQUENCIES: FrequencyPreset[] = [
  { value: String(HOUR), key: 'frequency.everyHour' },
  { value: String(6 * HOUR), key: 'frequency.every6Hours' },
  { value: String(DAY), key: 'frequency.daily' },
  { value: String(7 * DAY), key: 'frequency.weekly' },
];

export const RETRAIN_FREQUENCIES: FrequencyPreset[] = [
  { value: String(DAY), key: 'frequency.daily' },
  { value: String(7 * DAY), key: 'frequency.weekly' },
  { value: String(14 * DAY), key: 'frequency.every2Weeks' },
  { value: String(30 * DAY), key: 'frequency.every30Days' },
];

/** Presets as translated select options. */
export function presetOptions(t: MonitoringT, presets: FrequencyPreset[]): SelectOption[] {
  return presets.map((p) => ({ value: p.value, label: t(p.key) }));
}

/** Human label for an interval in seconds ("Every 6 hours", "Every 2 days"). */
export function formatInterval(t: MonitoringT, seconds: number): string {
  if (seconds % DAY === 0) {
    const d = seconds / DAY;
    return d === 1 ? t('frequency.daily') : t('frequency.everyDays', { count: d });
  }
  if (seconds % HOUR === 0) {
    const h = seconds / HOUR;
    return h === 1 ? t('frequency.everyHour') : t('frequency.everyHours', { count: h });
  }
  const m = Math.max(1, Math.round(seconds / MINUTE));
  return m === 1 ? t('frequency.everyMinute') : t('frequency.everyMinutes', { count: m });
}

/**
 * Frequency options for a select, keeping a stored interval or cron that is
 * not one of the presets so saving never silently changes it.
 */
export function frequencyOptions(
  t: MonitoringT,
  presets: SelectOption[],
  intervalSeconds: number | null,
  cron: string | null,
): SelectOption[] {
  const opts = [...presets];
  if (cron) opts.push({ value: `cron:${cron}`, label: t('frequency.custom', { cron }) });
  else if (intervalSeconds && !presets.some((p) => p.value === String(intervalSeconds))) {
    opts.push({ value: String(intervalSeconds), label: formatInterval(t, intervalSeconds) });
  }
  return opts;
}

/** Select value for a stored schedule (falls back to the given default preset). */
export function frequencyValue(
  intervalSeconds: number | null,
  cron: string | null,
  fallback: string,
): string {
  if (cron) return `cron:${cron}`;
  return intervalSeconds ? String(intervalSeconds) : fallback;
}

/** Turn a frequency select value back into the API's interval/cron pair. */
export function frequencyToBody(value: string): { interval_seconds?: number; cron?: string } {
  if (value.startsWith('cron:')) return { cron: value.slice(5) };
  return { interval_seconds: Number(value) };
}

/** Parse a strictly positive number from a text field; null when invalid. */
export function parsePositive(raw: string): number | null {
  const n = Number(raw.trim());
  return raw.trim() !== '' && Number.isFinite(n) && n > 0 ? n : null;
}

/** Locale-aware date and time, or a dash when missing. */
export function formatDateTime(iso: string | null | undefined): string {
  return iso ? formatDateTimeLocale(iso) : '-';
}

export function formatMetric(v: number | null | undefined): string {
  if (v == null) return '-';
  return Math.abs(v) >= 1000 ? formatFixed(v, 1) : formatFixed(v, 4);
}

/** "0.02" for absolute margins, "5%" for relative ones (stored as a fraction). */
export function formatMargin(margin: number, type: 'absolute' | 'relative'): string {
  if (type === 'relative') return formatPercent(margin, 2);
  return formatDecimal(margin, 6);
}

/** Plain-language delivery outcome, e.g. "queued" -> "Webhooks notified". */
export function describeNotifications(t: MonitoringT, n: Record<string, string>): string {
  const parts: string[] = [];
  if (n.webhook) {
    parts.push(
      n.webhook === 'queued'
        ? t('notify.webhooksNotified')
        : t('notify.webhooksStatus', { status: n.webhook }),
    );
  }
  if (n.email) {
    parts.push(
      n.email === 'not_configured'
        ? t('notify.emailNotConfigured')
        : n.email === 'sent'
          ? t('notify.emailSent')
          : t('notify.emailStatus', { status: n.email }),
    );
  }
  return parts.join(' · ');
}
