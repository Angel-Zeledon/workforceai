import { formatNumber } from '@/i18n/format';
import type { Light } from './valreportTypes';

export const LIGHT_PILL: Record<Light, string> = {
  green: 'pill-success',
  amber: 'pill-warn',
  red: 'pill-danger',
  grey: 'pill-neutral',
};

/** A test value with the precision a validator reads. */
export function fmtValue(v: number | null | undefined, digits = 3): string {
  return formatNumber(v, { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}
