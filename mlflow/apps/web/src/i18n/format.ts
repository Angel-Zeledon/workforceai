/**
 * Locale-aware formatting for dates and numbers.
 *
 * Use these instead of ad-hoc `toLocaleString()` / `new Intl.*` calls so
 * every screen follows the interface language. They read the active
 * language at call time, so call them during render from a component that
 * uses `useTranslation()` (which re-renders it on a language switch).
 *
 * The regional variant comes from the browser when it matches the active
 * language (an `en-GB` browser gets day-first dates in English); otherwise
 * `en-US` / `es-419` (Latin-American Spanish).
 */
import { currentLanguage, type Language } from '@/i18n';

/** Shown for a missing value (null, undefined, NaN, unparsable date). */
export const EMPTY_VALUE = '—';

const DEFAULT_REGION: Record<Language, string> = { en: 'en-US', es: 'es-419' };

/** BCP-47 tag handed to `Intl` for the active language. */
export function intlLocale(): string {
  const lang = currentLanguage();
  const browser =
    typeof navigator === 'undefined'
      ? []
      : (navigator.languages?.length ? navigator.languages : [navigator.language]);
  const match = browser.find((l) => l && l.toLowerCase().split('-')[0] === lang);
  return match ?? DEFAULT_REGION[lang];
}

const cache = new Map<string, Intl.NumberFormat | Intl.DateTimeFormat | Intl.RelativeTimeFormat>();

function cached<T extends Intl.NumberFormat | Intl.DateTimeFormat | Intl.RelativeTimeFormat>(
  kind: string,
  opts: object,
  make: (locale: string) => T,
): T {
  const locale = intlLocale();
  const key = `${kind}|${locale}|${JSON.stringify(opts)}`;
  let f = cache.get(key) as T | undefined;
  if (!f) {
    f = make(locale);
    cache.set(key, f);
  }
  return f;
}

export type DateInput = string | number | Date | null | undefined;

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

function toDate(v: DateInput): Date | null {
  if (v === null || v === undefined || v === '') return null;
  const d = v instanceof Date ? v : new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Date-only strings (`YYYY-MM-DD`) parse as UTC midnight; format them in UTC so they never shift a day. */
function isDateOnly(v: DateInput): boolean {
  return typeof v === 'string' && DATE_ONLY.test(v);
}

const DATE_STYLES = {
  date: { dateStyle: 'medium' },
  datetime: { dateStyle: 'medium', timeStyle: 'short' },
  time: { timeStyle: 'short' },
  short: { month: 'short', day: 'numeric' },
} satisfies Record<string, Intl.DateTimeFormatOptions>;

export type DateStyle = keyof typeof DATE_STYLES;

/**
 * Format a date / ISO string. `style`: `datetime` (default, "Nov 12, 2026,
 * 3:04 PM"), `date`, `time` or `short` ("Nov 12"). Pass raw
 * `Intl.DateTimeFormatOptions` for anything else.
 */
export function formatDate(
  value: DateInput,
  style: DateStyle | Intl.DateTimeFormatOptions = 'datetime',
): string {
  const d = toDate(value);
  if (!d) return EMPTY_VALUE;
  const base = typeof style === 'string' ? DATE_STYLES[style] : style;
  const opts: Intl.DateTimeFormatOptions = isDateOnly(value) ? { ...base, timeZone: 'UTC' } : base;
  return cached('dt', opts, (l) => new Intl.DateTimeFormat(l, opts)).format(d);
}

/** `formatDate(value, 'datetime')`. */
export function formatDateTime(value: DateInput): string {
  return formatDate(value, 'datetime');
}

const RELATIVE_STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['second', 60],
  ['minute', 60],
  ['hour', 24],
  ['day', 7],
  ['week', 4.345],
  ['month', 12],
  ['year', Number.POSITIVE_INFINITY],
];

/** "3 minutes ago" / "hace 3 minutos"; `now` is injectable for tests. */
export function formatRelativeTime(value: DateInput, now: number = Date.now()): string {
  const d = toDate(value);
  if (!d) return EMPTY_VALUE;
  let delta = (d.getTime() - now) / 1000;
  const rtf = cached('rt', { numeric: 'auto' }, (l) => new Intl.RelativeTimeFormat(l, { numeric: 'auto' }));
  for (const [unit, size] of RELATIVE_STEPS) {
    if (Math.abs(delta) < size) return rtf.format(Math.round(delta), unit);
    delta /= size;
  }
  return formatDate(d, 'date');
}

function isNum(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

/** Plain number with locale grouping/decimal marks. */
export function formatNumber(value: number | null | undefined, opts: Intl.NumberFormatOptions = {}): string {
  if (!isNum(value)) return EMPTY_VALUE;
  return cached('n', opts, (l) => new Intl.NumberFormat(l, opts)).format(value);
}

/** Integer count with locale grouping. */
export function formatInteger(value: number | null | undefined): string {
  return formatNumber(value, { maximumFractionDigits: 0 });
}

/** Metric-style number with at most `digits` decimals (default 4). Drops trailing zeros: NOT a `toFixed` replacement — use `formatFixed`. */
export function formatDecimal(value: number | null | undefined, digits = 4): string {
  return formatNumber(value, { maximumFractionDigits: digits });
}

/** A 0..1 fraction as a percentage: `formatPercent(0.1234)` -> "12.3%". */
export function formatPercent(value: number | null | undefined, digits = 1): string {
  return formatNumber(value, { style: 'percent', maximumFractionDigits: digits });
}

/** Compact magnitude: 12_300 -> "12K" / "12 mil". */
export function formatCompact(value: number | null | undefined): string {
  return formatNumber(value, { notation: 'compact', maximumFractionDigits: 1 });
}

/** Exactly `digits` decimals with locale marks: the locale-aware `toFixed`. */
export function formatFixed(value: number | null | undefined, digits = 2): string {
  return formatNumber(value, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

const BYTE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB'];

/** Binary size: 1536 -> "1.5 KB" / "1,5 KB". */
export function formatBytes(value: number | null | undefined): string {
  if (!isNum(value) || value < 0) return EMPTY_VALUE;
  let v = value;
  let i = 0;
  while (v >= 1024 && i < BYTE_UNITS.length - 1) {
    v /= 1024;
    i += 1;
  }
  const digits = i === 0 ? 0 : v < 10 ? 2 : 1;
  return `${formatFixed(v, digits)} ${BYTE_UNITS[i]}`;
}

/** Elapsed time from milliseconds: "850 ms", "12.3 s", "4m 05s", "2h 07m". */
export function formatDuration(ms: number | null | undefined): string {
  if (!isNum(ms) || ms < 0) return EMPTY_VALUE;
  if (ms < 1000) return `${formatInteger(Math.round(ms))} ms`;
  const s = ms / 1000;
  if (s < 60) return `${formatFixed(s, 1)} s`;
  // Round once, then split, so 119.6 s reads "2m 00s" and never "1m 60s".
  const total = Math.round(s);
  const m = Math.floor(total / 60);
  if (m < 60) return `${m}m ${String(total % 60).padStart(2, '0')}s`;
  const mins = Math.round(s / 60);
  return `${Math.floor(mins / 60)}h ${String(mins % 60).padStart(2, '0')}m`;
}
