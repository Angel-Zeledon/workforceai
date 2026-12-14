/** Pure helpers of dashboard depth: theme colours, conditional-format tones, cross-filters, drill links, phone layout, scales. */
import type {
  CrossFilter,
  DashboardPanelSpec,
  DashboardSchema,
  DashboardTheme,
  PanelClick,
  PanelKind,
  PanelResult,
  Tone,
} from '@/api/dashboardTypes';

// ───────────────────────────── theme colours

/** The built-in default palette (used until `GET /dashboard-schema` answers, or when it fails). */
export const FALLBACK_COLORS = ['#2563eb', '#16a34a', '#d97706', '#9333ea', '#dc2626', '#0891b2', '#db2777', '#65a30d'];
export const TONE_COLORS: Record<Tone, string> = {
  good: '#15803d',
  warn: '#b45309',
  bad: '#b91c1c',
  info: '#1d4ed8',
  muted: '#71717a',
};
const HEX = /^#[0-9a-fA-F]{6}$/;

/** Series colours of a dashboard theme: the palette's eight colours, the accent replacing the first. */
export function themeColors(theme: DashboardTheme | null | undefined, schema?: Pick<DashboardSchema, 'themes'> | null): string[] {
  const found = schema?.themes.find((p) => p.id === (theme?.palette ?? 'default'));
  const base = found?.colors?.length ? [...found.colors] : [...FALLBACK_COLORS];
  if (theme?.accent && HEX.test(theme.accent)) base[0] = theme.accent;
  return base;
}

export function toneColor(tone: Tone, schema?: Pick<DashboardSchema, 'tones'> | null): string {
  return schema?.tones?.[tone] ?? TONE_COLORS[tone];
}

/** `#rrggbb` as `rgba(r,g,b,a)`. */
export function withAlpha(hex: string, alpha: number): string {
  if (!HEX.test(hex)) return hex;
  const n = Number.parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${Math.min(1, Math.max(0, alpha)).toFixed(2)})`;
}

// ───────────────────────────── scales

/** 0.12..0.95 opacity for `v` between `lo` and `hi` (a flat range gets the middle). */
export function scaleAlpha(v: number, lo: number, hi: number): number {
  if (!Number.isFinite(v)) return 0;
  if (hi <= lo) return 0.55;
  return 0.12 + ((Math.min(hi, Math.max(lo, v)) - lo) / (hi - lo)) * 0.83;
}

/** Lowest and highest finite value of a matrix (null cells skipped); `null` when it has none. */
export function matrixRange(values: ReadonlyArray<ReadonlyArray<number | null>>): { lo: number; hi: number } | null {
  let lo = Infinity;
  let hi = -Infinity;
  for (const row of values) {
    for (const v of row) {
      if (typeof v === 'number' && Number.isFinite(v)) {
        lo = Math.min(lo, v);
        hi = Math.max(hi, v);
      }
    }
  }
  return lo === Infinity ? null : { lo, hi };
}

/** Fill of a heat cell / map region: the base colour at a strength scaled to the data range, or `null` when empty. */
export function heatFill(v: number | null | undefined, range: { lo: number; hi: number } | null, base: string): string | null {
  if (typeof v !== 'number' || !range) return null;
  return withAlpha(base, scaleAlpha(v, range.lo, range.hi));
}

/** Text colour that stays readable on a heat fill of this strength. */
export function heatTextOn(v: number, range: { lo: number; hi: number }): string {
  return scaleAlpha(v, range.lo, range.hi) > 0.6 ? '#ffffff' : 'currentColor';
}

/** Heat cell label: a percent matrix shows `12%`, otherwise a short number. */
export function heatLabel(v: number | null | undefined, percent: boolean | undefined, locale: string): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '';
  try {
    if (percent) return new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(v) + '%';
    return new Intl.NumberFormat(locale, { maximumFractionDigits: Math.abs(v) >= 100 ? 0 : 1, notation: Math.abs(v) >= 10000 ? 'compact' : 'standard' }).format(v);
  } catch {
    return String(v);
  }
}

// ───────────────────────────── conditional-format tones

/** Tone to a short word of the UI language key (tones.good ...). */
export const TONES: Tone[] = ['good', 'warn', 'bad', 'info', 'muted'];

/** The tones present in a panel result (kpi/gauge, table cells, chart points), for the legend and the aria summary. */
export function tonesOf(p: Pick<PanelResult, 'tone' | 'cell_tones' | 'point_tones'>): Tone[] {
  const found = new Set<Tone>();
  if (p.tone) found.add(p.tone);
  for (const r of p.cell_tones ?? []) for (const c of r) if (c) found.add(c);
  for (const c of p.point_tones ?? []) if (c) found.add(c);
  return TONES.filter((x) => found.has(x));
}

// ───────────────────────────── cross-filters

export type CrossMap = Record<string, CrossFilter>;
export const MAX_CROSS_COLUMNS = 4;

/** Click on a mark: select `value` of `column` (from `panelId`); the same click again clears it. */
export function toggleCross(cross: CrossMap, column: string, value: string, panelId: string): CrossMap {
  const cur = cross[column];
  if (cur && cur.values.length === 1 && cur.values[0] === value && cur.from === panelId) {
    const { [column]: _gone, ...rest } = cross;
    void _gone;
    return rest;
  }
  const next: CrossMap = { ...cross };
  delete next[column];
  const keys = Object.keys(next);
  // The server takes at most four columns: the oldest pick makes room.
  while (keys.length >= MAX_CROSS_COLUMNS) delete next[keys.shift() as string];
  next[column] = { values: [value], from: panelId };
  return next;
}

export function removeCross(cross: CrossMap, column: string): CrossMap {
  const { [column]: _gone, ...rest } = cross;
  void _gone;
  return rest;
}

export interface CrossChip {
  column: string;
  values: string[];
  from?: string;
}
export function crossChips(cross: CrossMap): CrossChip[] {
  return Object.entries(cross).map(([column, e]) => ({ column, values: e.values, from: e.from }));
}

/** The value of a mark is selected in the current cross-filter (so the mark is drawn as picked). */
export function isPicked(cross: CrossMap | undefined, click: PanelClick | undefined, label: string): boolean {
  if (!cross || !click) return false;
  return cross[click.column]?.values.includes(label) ?? false;
}

/** `?cross=` value of a drill into another dashboard: `{column: [values]}` as JSON. */
export function crossToParam(column: string, value: string): string {
  return JSON.stringify({ [column]: [value] });
}

/** Parse `?cross=`: a JSON object of column -> value or list of values (anything else is ignored). */
export function parseCrossParam(text: string | null | undefined): CrossMap {
  if (!text) return {};
  try {
    const raw: unknown = JSON.parse(text);
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
    const out: CrossMap = {};
    for (const [col, v] of Object.entries(raw as Record<string, unknown>)) {
      if (Object.keys(out).length >= MAX_CROSS_COLUMNS) break;
      const list = (Array.isArray(v) ? v : [v])
        .filter((x): x is string | number => typeof x === 'string' || typeof x === 'number')
        .map((x) => String(x).slice(0, 200))
        .slice(0, 20);
      if (col && list.length) out[col] = { values: list };
    }
    return out;
  } catch {
    return {};
  }
}

// ───────────────────────────── drill links

/** Explore link of a panel's data source with the clicked value as a filter (`?dataset=&filter=col:value`). */
export function exploreLink(wsId: string, dataSourceId: string | undefined, column: string, value: string): string {
  const q = new URLSearchParams();
  if (dataSourceId) q.set('dataset', dataSourceId);
  q.set('filter', `${column}:${value}`);
  return `/workspaces/${wsId}/explore?${q.toString()}`;
}

/** Dashboard link of a drill: the target dashboard with the clicked value as a cross filter. */
export function dashboardDrillLink(wsId: string, dashboardId: string, column: string, value: string): string {
  return `/workspaces/${wsId}/dashboards/${dashboardId}?cross=${encodeURIComponent(crossToParam(column, value))}`;
}

// ───────────────────────────── annotations

/** `panel:<id>` or `panel:<id>@<x label>`. */
export function anchorOf(panelId: string, xLabel?: string): string {
  const a = xLabel ? `panel:${panelId}@${xLabel}` : `panel:${panelId}`;
  return a.slice(0, 96);
}

export function parseAnchor(anchor: string | null | undefined): { panel: string; x: string | null } | null {
  if (!anchor?.startsWith('panel:')) return null;
  const rest = anchor.slice(6);
  const at = rest.indexOf('@');
  return at < 0 ? { panel: rest, x: null } : { panel: rest.slice(0, at), x: rest.slice(at + 1) };
}

/** Panels that can take a note on a mark (they have a time or category axis). */
export const ANNOTATABLE: PanelKind[] = ['line', 'area', 'bar', 'stacked_bar', 'stacked_area', 'combo'];

/** Comment counts per panel id (a note on a mark counts for its panel). */
export function commentCounts(comments: ReadonlyArray<{ anchor: string | null }>): Record<string, number> {
  const out: Record<string, number> = {};
  for (const c of comments) {
    const a = parseAnchor(c.anchor);
    if (a) out[a.panel] = (out[a.panel] ?? 0) + 1;
  }
  return out;
}

// ───────────────────────────── phone layout

/** Panels in phone order: `mobile.order` first (ascending), then the rest in their place; hidden ones split off. */
export function phoneLayout<T extends { mobile?: { order?: number; hide?: boolean } }>(
  panels: readonly T[],
): { visible: T[]; hidden: T[] } {
  const keyed = panels.map((p, i) => ({ p, i, o: p.mobile?.order ?? Number.POSITIVE_INFINITY }));
  keyed.sort((a, b) => (a.o === b.o ? a.i - b.i : a.o - b.o));
  const ordered = keyed.map((k) => k.p);
  return { visible: ordered.filter((p) => !p.mobile?.hide), hidden: ordered.filter((p) => p.mobile?.hide) };
}

/** The `mobile` option of a form: empty values are dropped, `undefined` when nothing is left. */
export function cleanMobile(order: number | null | undefined, hide: boolean): DashboardPanelSpec['mobile'] {
  const out: NonNullable<DashboardPanelSpec['mobile']> = {};
  if (typeof order === 'number' && Number.isInteger(order) && order >= 1 && order <= 99) out.order = order;
  if (hide) out.hide = true;
  return Object.keys(out).length ? out : undefined;
}

// ───────────────────────────── freshness

export function isStale(f: PanelResult['freshness']): boolean {
  return !!f && (f.stale === true || f.refresh_failed);
}

// ───────────────────────────── csv

/** RFC 4180 CSV of a table (quotes doubled; a leading `= + - @` is prefixed with `'` so sheets do not run it). */
export function rowsToCsv(columns: readonly string[], rows: ReadonlyArray<ReadonlyArray<unknown>>): string {
  const cell = (v: unknown) => {
    let s = v === null || v === undefined ? '' : String(v);
    if (typeof v === 'string' && /^[=+\-@]/.test(s)) s = `'${s}`;
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [columns.map(cell).join(','), ...rows.map((r) => r.map(cell).join(','))].join('\r\n') + '\r\n';
}

// ───────────────────────────── calculations

/** Column slug the formulas use (same rule as the server): lower case, runs of other characters become `_`, a leading non-letter gets `c_`. */
export function columnSlug(name: string): string {
  const s = String(name).toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  return /^[a-z]/.test(s) ? s : `c_${s}`;
}

// ───────────────────────────── templates

export interface SlotLike {
  key: string;
  kinds: readonly string[];
}

/** Columns of a data source a template slot may take (by kind; a slot with no kinds takes any). */
export function columnsForSlot<C extends { kind: string }>(columns: readonly C[], slot: SlotLike): C[] {
  return slot.kinds.length ? columns.filter((c) => slot.kinds.includes(c.kind)) : [...columns];
}

/** Slots still without a column. */
export function missingSlots(slots: readonly SlotLike[], mapping: Record<string, string>): string[] {
  return slots.filter((s) => !mapping[s.key]).map((s) => s.key);
}

/** The mapping with columns that do not exist (in the chosen data source) removed. */
export function pruneMapping(mapping: Record<string, string>, columns: readonly { name: string }[]): Record<string, string> {
  const names = new Set(columns.map((c) => c.name));
  return Object.fromEntries(Object.entries(mapping).filter(([, v]) => names.has(v)));
}

/** A localized text of the UI language, falling back to English. */
export function pick(text: { en: string; es: string } | undefined, language: string): string {
  if (!text) return '';
  return language.startsWith('es') ? text.es || text.en : text.en || text.es;
}

/** TanStack Query key of a dashboard's comments. */
export const dashboardCommentsKey = (id: string) => ['dashboard-comments', id] as const;
