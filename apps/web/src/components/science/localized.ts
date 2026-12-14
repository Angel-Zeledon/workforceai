import type { Bilingual, Label } from '@/api/science';

export type Lang = 'en' | 'es';

/** The catalog is bilingual: pick by the interface language (`i18n.language`). */
export function langOf(language: string | undefined): Lang {
  return (language ?? 'en').toLowerCase().startsWith('es') ? 'es' : 'en';
}

/** A catalog text or a result label (plain string or `{en, es}`) in one language. */
export function loc(value: Label | Bilingual | null | undefined, lang: Lang): string {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  return value[lang] || value.en || '';
}

/** A number the way a person reads it: up to 6 significant digits, exponent for extremes. */
export function fmtNum(v: unknown): string {
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return String(v);
    if (v === 0) return '0';
    const a = Math.abs(v);
    if (a >= 1e7 || a < 1e-4) return v.toExponential(4).replace(/\.?0+e/, 'e');
    return Number(v.toPrecision(6)).toLocaleString(undefined, { maximumFractionDigits: 10 });
  }
  if (v === null || v === undefined) return '';
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  return String(v);
}
