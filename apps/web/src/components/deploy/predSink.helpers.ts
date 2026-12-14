/** Pure parts of the prediction-sink cards: form <-> API body, validation and number formatting. */
import {
  PRED_SINK_MAX_EXTRA_COLUMNS,
  PRED_SINK_SOURCES,
  PRED_WRITABLE_KINDS,
  type PredDestinationBody,
  type PredSinkBody,
  type PredSinkOn,
  type PredSinkSource,
} from '@/api/predSinkTypes';

export interface SinkForm {
  enabled: boolean;
  sources: PredSinkSource[];
  idColumn: string;
  extra: string[];
  retention: string;
}

export function emptySinkForm(): SinkForm {
  return { enabled: true, sources: ['batch', 'schedule'], idColumn: '', extra: [], retention: '' };
}

export function sinkToForm(s: PredSinkOn): SinkForm {
  return {
    enabled: s.enabled,
    sources: PRED_SINK_SOURCES.filter((x) => s.sources.includes(x)),
    idColumn: s.id_column ?? '',
    extra: [...s.extra_columns],
    retention: s.retention_days ? String(s.retention_days) : '',
  };
}

export function formToBody(f: SinkForm): PredSinkBody {
  const days = Number.parseInt(f.retention, 10);
  return {
    enabled: f.enabled,
    sources: PRED_SINK_SOURCES.filter((x) => f.sources.includes(x)),
    id_column: f.idColumn.trim() || null,
    extra_columns: f.extra,
    retention_days: Number.isFinite(days) ? days : null,
  };
}

const COLUMN = /^[A-Za-z0-9_ .-]{1,120}$/;

/** Key under `predsink:problems.*` of the first thing wrong, or null. */
export function sinkProblem(f: SinkForm, maxRetention: number | null): string | null {
  if (f.sources.length === 0) return 'sources';
  if (f.idColumn.trim() && !COLUMN.test(f.idColumn.trim())) return 'idColumn';
  if (f.extra.length > PRED_SINK_MAX_EXTRA_COLUMNS) return 'extraMany';
  if (f.retention.trim()) {
    const n = Number(f.retention);
    if (!Number.isInteger(n) || n < 1 || n > 3650) return 'retention';
    if (maxRetention !== null && n > maxRetention) return 'retentionCap';
  }
  return null;
}

/** Add one extra column name; returns the list unchanged for blanks, duplicates, bad names or a full list. */
export function addExtra(list: string[], raw: string): string[] {
  const name = raw.trim();
  if (!name || !COLUMN.test(name) || list.includes(name) || list.length >= PRED_SINK_MAX_EXTRA_COLUMNS) return list;
  return [...list, name];
}

export function isWritableKind(kind: string): boolean {
  return (PRED_WRITABLE_KINDS as readonly string[]).includes(kind);
}

export interface DestForm {
  connectionId: string;
  table: string;
  mode: 'append' | 'merge';
  keys: string;
  create: boolean;
}

export function emptyDestForm(): DestForm {
  return { connectionId: '', table: '', mode: 'merge', keys: 'prediction_id', create: true };
}

export function parseKeys(raw: string): string[] {
  return [...new Set(raw.split(/[,\s]+/).map((k) => k.trim()).filter(Boolean))];
}

export function destToBody(f: DestForm): PredDestinationBody {
  return {
    connection_id: f.connectionId,
    target_table: f.table.trim(),
    mode: f.mode,
    keys: f.mode === 'merge' ? parseKeys(f.keys) : [],
    create_table: f.create,
  };
}

const TABLE = /^[A-Za-z_][A-Za-z0-9_$]{0,127}(\.[A-Za-z_][A-Za-z0-9_$]{0,127}){0,2}$/;

export function destProblem(f: DestForm): string | null {
  if (!f.connectionId) return 'connection';
  if (!TABLE.test(f.table.trim())) return 'table';
  if (f.mode === 'merge' && parseKeys(f.keys).length === 0) return 'keys';
  return null;
}

export function formatMeasure(measure: string, value: number | string | null | undefined, lang: string): string {
  if (value === null || value === undefined) return '-';
  if (typeof value === 'string') return value;
  const nf = (o: Intl.NumberFormatOptions) => new Intl.NumberFormat(lang, o).format(value);
  if (measure === 'error_rate' || measure === 'outcome_positive_rate') return nf({ style: 'percent', maximumFractionDigits: 1 });
  if (measure.startsWith('latency')) return `${nf({ maximumFractionDigits: 1 })} ms`;
  if (measure === 'drift_score') return nf({ maximumFractionDigits: 3 });
  return nf({ maximumFractionDigits: 2 });
}
