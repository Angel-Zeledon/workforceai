import { useEffect, useState } from 'react';
import { i18n } from '@/i18n';
import type { Scalar, WhatIfFeature, WhatIfMeta, WhatIfRow } from '@/api/whatif';

/** Wait for the value to stop changing for `ms` before using it (live sliders). */
export function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return settled;
}

export const DEBOUNCE_MS = 350;

/** The typical row: every feature at its typical value. */
export function typicalRow(meta: WhatIfMeta): WhatIfRow {
  const row: WhatIfRow = {};
  for (const f of meta.features) row[f.name] = f.typical ?? null;
  return row;
}

/** A slider step that gives about 200 positions over the observed range. */
export function sliderStep(f: WhatIfFeature): number {
  if (f.integer) return 1;
  const span = (f.max ?? 1) - (f.min ?? 0);
  if (!(span > 0)) return 0.01;
  const raw = span / 200;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const m = raw / pow;
  return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * pow;
}

export function sameRow(a: WhatIfRow, b: WhatIfRow): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) if (a[k] !== b[k]) return false;
  return true;
}

/** Which of the server's two sentences to show. */
export function pickText(text: { en: string; es: string }): string {
  return (i18n.language ?? 'en').startsWith('es') ? text.es : text.en;
}

export function show(v: Scalar | undefined): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(4)));
  return String(v);
}

/** The class the person most likely wants instead of the current one. */
export function defaultWantedClass(meta: WhatIfMeta, current: Scalar): string {
  const classes = meta.classes ?? [];
  const other = classes.filter((c) => c !== String(current));
  if (other.length === 0) return classes[0] ?? '';
  // For yes/no style outcomes prefer the last class (the "positive" one) when it is not the current one.
  return other[other.length - 1];
}
