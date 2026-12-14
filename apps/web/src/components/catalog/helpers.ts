/** Pure helpers of the catalog UI (kept out of the component files so they can be tested and reused). */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Certification, QualityPart, SensitivityClass } from '@/api/catalog';

export type TT = (key: string, options?: Record<string, unknown>) => string;

/** `t` for the catalog namespace without compile-time key checks (the catalogue tests check the keys). */
export function useC(): TT {
  const { t } = useTranslation('catalog');
  return t as unknown as TT;
}

export function certPill(c: Certification): string {
  return c === 'certified' ? 'pill-success' : c === 'deprecated' ? 'pill-warn' : 'pill-neutral';
}

export function sensPill(s: SensitivityClass | null | undefined): string {
  switch (s) {
    case 'credential':
      return 'pill-danger';
    case 'pii':
    case 'phi':
    case 'financial':
    case 'confidential':
      return 'pill-warn';
    case 'internal':
    case 'public':
      return 'pill-neutral';
    default:
      return 'pill-neutral';
  }
}

export function freshPill(status: string | null | undefined): string {
  return status === 'fresh' ? 'pill-success' : status === 'stale' ? 'pill-danger' : 'pill-neutral';
}

/** A score as a pill: 80 and up good, 50 and up fair, else weak. */
export function scorePill(score: number): string {
  return score >= 80 ? 'pill-success' : score >= 50 ? 'pill-warn' : 'pill-danger';
}

/** What a quality part still lacks, as a share of its maximum (the bar of the trust panel). */
export function partShare(p: QualityPart): number {
  return p.max > 0 ? Math.max(0, Math.min(1, p.points / p.max)) : 0;
}

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}

/** Documented share of the columns as a whole percent (0 when there are none). */
export function docPercent(documented: number, total: number): number {
  return total > 0 ? Math.round((100 * documented) / total) : 0;
}
