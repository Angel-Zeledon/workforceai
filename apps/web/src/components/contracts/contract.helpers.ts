/** Pure helpers of the data contract card: the form rows, the JSON contract and what a dataset suggests. */

import type { ContractColumn, ContractDtype, DataContract } from '@/api/dataContracts';
import type { DatasetColumn } from '@/api/endpoints';

export const DTYPES: readonly ContractDtype[] = ['int', 'float', 'str', 'bool', 'datetime'];

/** One row of the form; numbers and lists are kept as text until the contract is built. */
export interface ContractRow {
  key: number;
  name: string;
  dtype: ContractDtype;
  nullable: boolean;
  min: string;
  max: string;
  /** Comma separated. */
  allowed: string;
  regex: string;
}

export interface ContractForm {
  rows: ContractRow[];
  minRows: string;
  maxAgeHours: string;
  dateColumn: string;
}

let nextKey = 1;
export function newRow(patch: Partial<ContractRow> = {}): ContractRow {
  return { key: nextKey++, name: '', dtype: 'str', nullable: true, min: '', max: '', allowed: '', regex: '', ...patch };
}

export const EMPTY_FORM: ContractForm = { rows: [], minRows: '', maxAgeHours: '', dateColumn: '' };

/** The contract dtype of a pandas-style dtype name. */
export function dtypeOf(profileDtype: string): ContractDtype {
  const d = profileDtype.toLowerCase();
  if (d.includes('bool')) return 'bool';
  if (d.includes('datetime') || d.startsWith('date') || d.includes('timestamp')) return 'datetime';
  if (d.includes('int')) return 'int';
  if (d.includes('float') || d.includes('double') || d.includes('decimal') || d === 'number') return 'float';
  return 'str';
}

/** A first contract that describes what the dataset looks like now: its columns, types and which can be empty. */
export function seedFromColumns(columns: readonly DatasetColumn[]): ContractRow[] {
  return columns.map((c) => newRow({ name: c.name, dtype: dtypeOf(c.dtype), nullable: c.missing > 0 }));
}

function num(text: string): number | null {
  const t = text.trim().replace(',', '.');
  if (t === '') return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : NaN;
}

export type FormProblem = 'noColumns' | 'noName' | 'duplicate' | 'badNumber' | 'badRegex' | 'ageNeedsDate';

/** First problem of the form, or null when the contract can be sent. */
export function formProblem(f: ContractForm): FormProblem | null {
  if (f.rows.length === 0 && f.minRows.trim() === '' && f.maxAgeHours.trim() === '') return 'noColumns';
  const seen = new Set<string>();
  for (const r of f.rows) {
    const name = r.name.trim();
    if (!name) return 'noName';
    if (seen.has(name)) return 'duplicate';
    seen.add(name);
    if (Number.isNaN(num(r.min)) || Number.isNaN(num(r.max))) return 'badNumber';
    if (r.regex.trim()) {
      try {
        new RegExp(r.regex);
      } catch {
        return 'badRegex';
      }
    }
  }
  for (const v of [f.minRows, f.maxAgeHours]) {
    const n = num(v);
    if (Number.isNaN(n) || (n !== null && n < 0)) return 'badNumber';
  }
  if (f.maxAgeHours.trim() !== '' && !f.dateColumn.trim()) return 'ageNeedsDate';
  return null;
}

function allowedValues(text: string, dtype: ContractDtype): Array<string | number | boolean> | undefined {
  const parts = text.split(',').map((p) => p.trim()).filter(Boolean);
  if (parts.length === 0) return undefined;
  if (dtype === 'int' || dtype === 'float') return parts.map((p) => Number(p.replace(',', '.'))).filter((n) => Number.isFinite(n));
  if (dtype === 'bool') return parts.map((p) => p.toLowerCase() === 'true');
  return parts;
}

/** The contract document the API takes. */
export function buildContract(f: ContractForm): DataContract {
  const columns: ContractColumn[] = f.rows.map((r) => {
    const col: ContractColumn = { name: r.name.trim(), dtype: r.dtype, nullable: r.nullable };
    const min = num(r.min);
    const max = num(r.max);
    if (min !== null) col.min = min;
    if (max !== null) col.max = max;
    const allowed = allowedValues(r.allowed, r.dtype);
    if (allowed) col.allowed_values = allowed;
    if (r.regex.trim()) col.regex = r.regex.trim();
    return col;
  });
  const contract: DataContract = { columns };
  const minRows = num(f.minRows);
  const maxAge = num(f.maxAgeHours);
  if (minRows !== null) contract.min_rows = minRows;
  if (maxAge !== null) contract.max_age_hours = maxAge;
  if (f.dateColumn.trim()) contract.date_column = f.dateColumn.trim();
  return contract;
}

/** Violations grouped for the summary: errors first, then warnings. */
export function bySeverity<T extends { severity: string }>(items: readonly T[]): T[] {
  return [...items].sort((a, b) => Number(b.severity === 'error') - Number(a.severity === 'error'));
}
