import { formatNumber } from '@/i18n/format';

/** Metrics shown as percentage points (differences of rates). */
const POINTS = new Set([
  'demographic_parity_difference',
  'equal_opportunity_difference',
  'equalized_odds_difference',
  'error_rate_gap',
]);

export function metricText(metric: string, value: number): string {
  return POINTS.has(metric) ? `${formatNumber(value * 100, { maximumFractionDigits: 1 })} pts` : formatNumber(value, { maximumFractionDigits: 2 });
}

