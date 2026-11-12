/** Shared helpers for the drift-alert and retraining panels. */

import type { SelectOption } from '@/components/ui/Select';

const MINUTE = 60;
const HOUR = 3600;
const DAY = 86400;

export const DRIFT_FREQUENCIES: SelectOption[] = [
  { value: String(HOUR), label: 'Every hour' },
  { value: String(6 * HOUR), label: 'Every 6 hours' },
  { value: String(DAY), label: 'Daily' },
  { value: String(7 * DAY), label: 'Weekly' },
];

export const RETRAIN_FREQUENCIES: SelectOption[] = [
  { value: String(DAY), label: 'Daily' },
  { value: String(7 * DAY), label: 'Weekly' },
  { value: String(14 * DAY), label: 'Every 2 weeks' },
  { value: String(30 * DAY), label: 'Every 30 days' },
];

/** Human label for an interval in seconds ("Every 6 hours", "Every 2 days"). */
export function formatInterval(seconds: number): string {
  if (seconds % DAY === 0) {
    const d = seconds / DAY;
    return d === 1 ? 'Daily' : `Every ${d} days`;
  }
  if (seconds % HOUR === 0) {
    const h = seconds / HOUR;
    return h === 1 ? 'Every hour' : `Every ${h} hours`;
  }
  const m = Math.max(1, Math.round(seconds / MINUTE));
  return m === 1 ? 'Every minute' : `Every ${m} minutes`;
}

/**
 * Frequency options for a select, keeping a stored interval or cron that is
 * not one of the presets so saving never silently changes it.
 */
export function frequencyOptions(
  presets: SelectOption[],
  intervalSeconds: number | null,
  cron: string | null,
): SelectOption[] {
  const opts = [...presets];
  if (cron) opts.push({ value: `cron:${cron}`, label: `Custom (cron ${cron})` });
  else if (intervalSeconds && !presets.some((p) => p.value === String(intervalSeconds))) {
    opts.push({ value: String(intervalSeconds), label: formatInterval(intervalSeconds) });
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

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? new Date(iso).toLocaleString() : '-';
}

export function formatMetric(v: number | null | undefined): string {
  if (v == null) return '-';
  return Math.abs(v) >= 1000 ? v.toFixed(1) : v.toFixed(4);
}

/** "0.02" for absolute margins, "5%" for relative ones (stored as a fraction). */
export function formatMargin(margin: number, type: 'absolute' | 'relative'): string {
  if (type === 'relative') return `${+(margin * 100).toFixed(2)}%`;
  return String(+margin.toFixed(6));
}

/** Plain-language delivery outcome, e.g. "queued" -> "Webhooks queued". */
export function describeNotifications(n: Record<string, string>): string {
  const parts: string[] = [];
  if (n.webhook) parts.push(`Webhooks ${n.webhook === 'queued' ? 'notified' : n.webhook}`);
  if (n.email) {
    parts.push(
      n.email === 'not_configured'
        ? 'Email not configured'
        : n.email === 'sent'
          ? 'Email sent'
          : `Email ${n.email}`,
    );
  }
  return parts.join(' · ');
}
