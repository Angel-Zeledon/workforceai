/** Form state of a generated tool panel and its conversion to / from the API `params`. */
import type { ScienceTool, ToolParam } from '@/api/science';
import { parseTable, pickColumns } from './tablePaste';

export interface TableState {
  mode: 'paste' | 'dataset';
  text: string;
  datasetId: string;
  select: string[];
}
export interface FileState {
  filename: string;
  content_b64: string;
  bytes: number;
}
/** One value per param name: string | boolean | string[] | TableState | FileState | null. */
export type FormValues = Record<string, unknown>;

export type FieldErrorKey = 'required' | 'notNumber' | 'notInteger' | 'tooSmall' | 'tooBig' | 'badJson' | 'noTable' | 'tooLarge';
export interface FieldError {
  key: FieldErrorKey;
  min?: number;
  max?: number;
}

export const MAX_FILE_BYTES = 8 * 1024 * 1024;

export const emptyTable = (): TableState => ({ mode: 'paste', text: '', datasetId: '', select: [] });

function initialValue(p: ToolParam): unknown {
  const d = p.default;
  switch (p.kind) {
    case 'bool':
      return d === true;
    case 'table':
      return emptyTable();
    case 'file':
      return null;
    case 'column':
      return p.multi ? (Array.isArray(d) ? d.map(String) : []) : d == null ? '' : String(d);
    case 'json':
      return d == null ? '' : JSON.stringify(d, null, 2);
    case 'numbers':
      return Array.isArray(d) ? d.join(', ') : d == null ? '' : String(d);
    default:
      return d == null ? '' : String(d);
  }
}

export function initialForm(tool: ScienceTool): FormValues {
  return Object.fromEntries(tool.params.map((p) => [p.name, initialValue(p)]));
}

function tableToText(columns: Record<string, unknown[]>): string {
  const names = Object.keys(columns);
  const n = Math.min(5000, Math.max(0, ...names.map((k) => columns[k]!.length)));
  const lines = [names.join('\t')];
  for (let i = 0; i < n; i++) lines.push(names.map((k) => String(columns[k]![i] ?? '')).join('\t'));
  return lines.join('\n');
}

/** A form prefilled from API params (an example, a stored run, a sweep). Unknown params are ignored. */
export function formFromParams(tool: ScienceTool, params: Record<string, unknown>): FormValues {
  const form = initialForm(tool);
  for (const p of tool.params) {
    const v = params[p.name];
    if (v === undefined) continue;
    switch (p.kind) {
      case 'bool':
        form[p.name] = v === true;
        break;
      case 'table': {
        const t = v as { columns?: Record<string, unknown[]>; dataset_id?: string; select?: string[] };
        form[p.name] = t.dataset_id
          ? { mode: 'dataset', text: '', datasetId: t.dataset_id, select: t.select ?? [] }
          : { ...emptyTable(), text: tableToText(t.columns ?? {}) };
        break;
      }
      case 'file': {
        const f = v as { filename?: string; content_b64?: string };
        form[p.name] = f?.content_b64 ? { filename: f.filename ?? 'file', content_b64: f.content_b64, bytes: Math.floor((f.content_b64.length * 3) / 4) } : null;
        break;
      }
      case 'column':
        form[p.name] = p.multi ? (Array.isArray(v) ? v.map(String) : [String(v)]) : String(v);
        break;
      case 'json':
        form[p.name] = JSON.stringify(v, null, 2);
        break;
      case 'numbers':
        form[p.name] = Array.isArray(v) ? v.join(', ') : String(v);
        break;
      default:
        form[p.name] = String(v);
    }
  }
  return form;
}

export interface Converted {
  params: Record<string, unknown>;
  errors: Record<string, FieldError>;
}

/** Form -> API params. Empty optional fields are left out; invalid fields give an error key. */
export function paramsFromForm(tool: ScienceTool, form: FormValues): Converted {
  const params: Record<string, unknown> = {};
  const errors: Record<string, FieldError> = {};
  for (const p of tool.params) {
    const raw = form[p.name];
    const fail = (e: FieldError) => {
      errors[p.name] = e;
    };
    const empty = () => (p.required ? fail({ key: 'required' }) : undefined);
    switch (p.kind) {
      case 'bool':
        params[p.name] = raw === true;
        break;
      case 'number':
      case 'integer': {
        const s = String(raw ?? '').trim();
        if (s === '') {
          empty();
          break;
        }
        const n = Number(s);
        if (!Number.isFinite(n)) fail({ key: 'notNumber' });
        else if (p.kind === 'integer' && !Number.isInteger(n)) fail({ key: 'notInteger' });
        else if (p.min != null && n < p.min) fail({ key: 'tooSmall', min: p.min });
        else if (p.max != null && n > p.max) fail({ key: 'tooBig', max: p.max });
        else params[p.name] = n;
        break;
      }
      case 'choice': {
        const s = String(raw ?? '');
        if (s === '') {
          empty();
          break;
        }
        const c = p.choices?.find((x) => String(x.value) === s);
        params[p.name] = c ? c.value : s;
        break;
      }
      case 'json': {
        const s = String(raw ?? '').trim();
        if (s === '') {
          empty();
          break;
        }
        try {
          params[p.name] = JSON.parse(s);
        } catch {
          fail({ key: 'badJson' });
        }
        break;
      }
      case 'file': {
        const f = raw as FileState | null;
        if (!f) empty();
        else if (f.bytes > MAX_FILE_BYTES) fail({ key: 'tooLarge' });
        else params[p.name] = { filename: f.filename, content_b64: f.content_b64 };
        break;
      }
      case 'table': {
        const t = (raw as TableState | undefined) ?? emptyTable();
        if (t.mode === 'dataset') {
          if (!t.datasetId) empty();
          else params[p.name] = { dataset_id: t.datasetId, select: t.select };
        } else {
          const parsed = parseTable(t.text);
          if (!parsed) {
            if (t.text.trim()) fail({ key: 'noTable' });
            else empty();
          } else params[p.name] = { columns: pickColumns(parsed, null) };
        }
        break;
      }
      case 'column': {
        if (p.multi) {
          const list = (raw as string[] | undefined) ?? [];
          if (list.length === 0) empty();
          else params[p.name] = list;
        } else {
          const s = String(raw ?? '');
          if (s === '') empty();
          else params[p.name] = s;
        }
        break;
      }
      default: {
        // text, textarea, expression, numbers, smiles: sent as typed.
        const s = String(raw ?? '');
        if (s.trim() === '') empty();
        else params[p.name] = s;
      }
    }
  }
  return { params, errors };
}

/** Column names the table param offers to its `column` params. */
export function tableColumnNames(state: TableState | undefined, datasetColumns: string[] | undefined): string[] {
  if (!state) return [];
  if (state.mode === 'dataset') {
    const all = datasetColumns ?? [];
    return state.select.length ? state.select.filter((n) => all.length === 0 || all.includes(n)) : all;
  }
  return parseTable(state.text)?.names ?? [];
}
