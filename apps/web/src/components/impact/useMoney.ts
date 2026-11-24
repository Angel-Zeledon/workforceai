import { formatNumber } from '@/i18n/format';

/** Currency formatter of the active language (cents only for small amounts). */
export function useMoney(currency: string) {
  return (v: number) =>
    formatNumber(v, { style: 'currency', currency, maximumFractionDigits: Math.abs(v) < 100 ? 2 : 0 });
}
