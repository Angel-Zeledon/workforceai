/** Pure helpers of the labeling screens: shortcuts, spans, boxes, colors, kappa words. */
import type { Box, LabelDef, LabelValue, LabelingTask, Span } from '@/api/labeling';

export const PALETTE = ['#2563eb', '#16a34a', '#d97706', '#9333ea', '#dc2626', '#0891b2', '#db2777', '#65a30d'];

/** The color of a label: the one set in the schema, else one from the palette by position. */
export function labelColor(labels: LabelDef[], name: string): string {
  const i = labels.findIndex((l) => l.name === name);
  return labels[i]?.color ?? PALETTE[(i < 0 ? 0 : i) % PALETTE.length]!;
}

/** Keyboard key -> label name (keys are lower-case single characters). */
export function shortcutMap(labels: LabelDef[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const l of labels) if (l.key && !(l.key in out)) out[l.key.toLowerCase()] = l.name;
  return out;
}

/** Add or remove ``name`` from a multi-label answer; the result stays sorted and unique. */
export function toggleLabel(selected: string[], name: string): string[] {
  return selected.includes(name) ? selected.filter((x) => x !== name) : [...selected, name].sort();
}

/** A selection in a text as a span, or ``null`` when it is empty. Trims spaces at both ends. */
export function spanFromSelection(text: string, start: number, end: number, label: string): Span | null {
  let a = Math.max(0, Math.min(start, end));
  let b = Math.min(text.length, Math.max(start, end));
  while (a < b && /\s/.test(text[a]!)) a += 1;
  while (b > a && /\s/.test(text[b - 1]!)) b -= 1;
  return b > a ? { start: a, end: b, label } : null;
}

export function overlapsAny(spans: Span[], s: Span): boolean {
  return spans.some((x) => s.start < x.end && x.start < s.end);
}

/** Adds a span unless it overlaps another; the list stays sorted by position. */
export function addSpan(spans: Span[], s: Span): Span[] {
  if (overlapsAny(spans, s)) return spans;
  return [...spans, s].sort((p, q) => p.start - q.start || p.end - q.end);
}

/** Splits a text into plain and labeled pieces to draw it. */
export function segments(text: string, spans: Span[]): { text: string; span: Span | null }[] {
  const out: { text: string; span: Span | null }[] = [];
  let pos = 0;
  for (const s of [...spans].sort((a, b) => a.start - b.start)) {
    if (s.start > pos) out.push({ text: text.slice(pos, s.start), span: null });
    out.push({ text: text.slice(s.start, s.end), span: s });
    pos = s.end;
  }
  if (pos < text.length) out.push({ text: text.slice(pos), span: null });
  return out;
}

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

/** A box (0..1 of the image) from two drag points, or ``null`` when it is too small to be on purpose. */
export function boxFromDrag(x0: number, y0: number, x1: number, y1: number, label: string, min = 0.01): Box | null {
  const ax = clamp01(Math.min(x0, x1));
  const ay = clamp01(Math.min(y0, y1));
  const bx = clamp01(Math.max(x0, x1));
  const by = clamp01(Math.max(y0, y1));
  const w = bx - ax;
  const h = by - ay;
  if (w < min || h < min) return null;
  return { x: round4(ax), y: round4(ay), w: round4(w), h: round4(h), label };
}

const round4 = (v: number) => Math.round(v * 10000) / 10000;

/** Is the answer ready to send? Single choice needs a label; the others may be empty on purpose. */
export function canSubmit(task: LabelingTask, value: LabelValue | null): boolean {
  if (task === 'classification') return typeof value === 'string' && value.length > 0;
  return Array.isArray(value);
}

/** Landis and Koch's band of a kappa value, as a catalogue key. */
export function kappaBand(k: number | null | undefined): string | null {
  if (k === null || k === undefined) return null;
  if (k < 0) return 'poor';
  if (k <= 0.2) return 'slight';
  if (k <= 0.4) return 'fair';
  if (k <= 0.6) return 'moderate';
  if (k <= 0.8) return 'substantial';
  return 'almost_perfect';
}

export function pct(v: number | null | undefined, digits = 0): string {
  return v === null || v === undefined ? '-' : `${(v * 100).toFixed(digits)}%`;
}

/** Plain text of an answer, for lists and tables. */
export function labelText(value: LabelValue | null | undefined): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  if (value.length === 0) return '-';
  if (typeof value[0] === 'string') return (value as string[]).join(', ');
  return (value as (Span | Box)[]).map((v) => v.label).join(', ');
}
