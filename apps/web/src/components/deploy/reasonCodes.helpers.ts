/** Pure helpers of the reason code editor: draft table edits, validation hints, printing. */
import type { ReasonEntry } from '@/api/reasonCodes';

export const MAX_TEXT = 200;

/** `a, b ;c` -> `['a','b','c']` (no empties, no repeats, order kept). */
export function parseFeatures(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[,;\n]/)) {
    const f = part.trim();
    if (f && !out.includes(f)) out.push(f);
  }
  return out;
}

export function nextCode(entries: ReasonEntry[], prefix = 'R'): string {
  const used = new Set(entries.map((e) => e.code.toUpperCase()));
  for (let i = 1; i < 1000; i++) {
    const code = `${prefix}${String(i).padStart(2, '0')}`;
    if (!used.has(code)) return code;
  }
  return `${prefix}999`;
}

export function blankEntry(entries: ReasonEntry[]): ReasonEntry {
  return { code: nextCode(entries), features: [], allowed: true, text: { en: '', es: '' } };
}

/** What stops this table from being saved (first problem), or `null`. Mirrors the server's checks. */
export type TableProblem =
  | { kind: 'code'; code: string }
  | { kind: 'duplicateCode'; code: string }
  | { kind: 'noInputs'; code: string }
  | { kind: 'twice'; feature: string; code: string }
  | { kind: 'text'; code: string }
  | { kind: 'noneAllowed' };

export function tableProblem(entries: ReasonEntry[], enabled: boolean): TableProblem | null {
  const codes = new Set<string>();
  const owner = new Map<string, string>();
  for (const e of entries) {
    if (!/^[A-Za-z][A-Za-z0-9_-]{0,15}$/.test(e.code)) return { kind: 'code', code: e.code };
    if (codes.has(e.code.toUpperCase())) return { kind: 'duplicateCode', code: e.code };
    codes.add(e.code.toUpperCase());
    if (e.features.length === 0) return { kind: 'noInputs', code: e.code };
    for (const f of e.features) {
      const prev = owner.get(f);
      if (prev) return { kind: 'twice', feature: f, code: e.code };
      owner.set(f, e.code);
    }
    if (e.allowed && (!e.text.en.trim() || !e.text.es.trim())) return { kind: 'text', code: e.code };
  }
  if (enabled && !entries.some((e) => e.allowed)) return { kind: 'noneAllowed' };
  return null;
}

/** Inputs of the model no code covers yet. */
export function unmapped(entries: ReasonEntry[], features: string[]): string[] {
  const mapped = new Set(entries.flatMap((e) => e.features));
  return features.filter((f) => !mapped.has(f));
}

/** Replace the `i`-th entry. */
export function patch(entries: ReasonEntry[], i: number, change: Partial<ReasonEntry>): ReasonEntry[] {
  return entries.map((e, k) => (k === i ? { ...e, ...change, generic: change.text ? false : e.generic } : e));
}

/** The table as the server stores it (no editor-only keys, trimmed texts). */
export function cleanEntries(entries: ReasonEntry[]): ReasonEntry[] {
  return entries.map((e) => ({
    code: e.code.trim(),
    features: e.features,
    allowed: e.allowed,
    text: { en: e.text.en.trim(), es: e.text.es.trim() },
    ...(e.note ? { note: e.note } : {}),
    ...(e.generic ? { generic: true } : {}),
  }));
}

/** Print an HTML page (the notice) through a hidden frame, then remove it. */
export function printHtml(html: string): void {
  const frame = document.createElement('iframe');
  frame.setAttribute('aria-hidden', 'true');
  frame.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0';
  frame.srcdoc = html;
  frame.onload = () => {
    frame.contentWindow?.focus();
    frame.contentWindow?.print();
    window.setTimeout(() => frame.remove(), 60_000);
  };
  document.body.appendChild(frame);
}
