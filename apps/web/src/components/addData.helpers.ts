import type { TFunction } from 'i18next';
import { errorMessage } from '@/api/client';
import { formatFixed, formatInteger } from '@/i18n/format';

/** `generic`: a format with reading settings that goes through inspect-file / upload-file. */
export type UploadFormat = 'csv' | 'excel' | 'parquet' | 'json' | 'generic';

const GENERIC_EXTENSIONS = ['.tsv', '.xlsm', '.ods', '.avro', '.orc', '.xml', '.ndjson', '.gz', '.zip'];

export const ACCEPTED_EXTENSIONS = [
  '.csv',
  '.xlsx',
  '.xls',
  '.parquet',
  '.json',
  '.jsonl',
  ...GENERIC_EXTENSIONS,
];

/** Format name the reading settings use (`tsv`, `ods`, `xml` ...), from the file name. */
export function extensionFormat(fileName: string): string | null {
  const m = /\.([a-z0-9]+)$/i.exec(fileName);
  const ext = m ? m[1].toLowerCase() : '';
  if (ext === 'xlsx' || ext === 'xls' || ext === 'xlsm') return 'excel';
  if (ext === 'ndjson') return 'jsonl';
  return ext || null;
}

/** Pick the upload format from a file name, or null when unsupported. */
export function formatForFile(fileName: string): UploadFormat | null {
  const lower = fileName.toLowerCase();
  if (lower.endsWith('.csv')) return 'csv';
  if (lower.endsWith('.xlsx') || lower.endsWith('.xls')) return 'excel';
  if (lower.endsWith('.parquet')) return 'parquet';
  if (lower.endsWith('.json') || lower.endsWith('.jsonl')) return 'json';
  if (GENERIC_EXTENSIONS.some((e) => lower.endsWith(e))) return 'generic';
  return null;
}

/** Mirrors the server's upload cap (`_MAX_UPLOAD_BYTES` in api/data_sources.py). */
export const MAX_UPLOAD_BYTES = 64 * 1024 * 1024;

/** `data_sources.name` column length on the server (`MAX_SOURCE_NAME`). */
export const MAX_NAME_LENGTH = 128;

/** Message when `file` is over the server limit, otherwise null. */
export function sizeError(file: File, t: TFunction<'data'>): string | null {
  if (file.size <= MAX_UPLOAD_BYTES) return null;
  return t('addData.tooBig', {
    name: file.name,
    size: formatFixed(file.size / 1024 / 1024, 1),
    max: formatInteger(MAX_UPLOAD_BYTES / 1024 / 1024),
  });
}

// pandas names the missing package when an optional reader is not installed.
const EXCEL_MISSING = /Missing optional dependency|No module named|ImportError/i;
const PARQUET_MISSING = /Unable to find a usable engine|Missing optional dependency|No module named|ImportError/i;

/** Turn an upload failure into a plain-language message. */
export function uploadErrorMessage(
  err: unknown,
  format: UploadFormat | null,
  t: TFunction<'data'>,
): string {
  const message = errorMessage(err);
  if (format === 'excel' && EXCEL_MISSING.test(message)) {
    return t('addData.excelMissing');
  }
  if (format === 'parquet' && PARQUET_MISSING.test(message)) {
    return t('addData.parquetMissing');
  }
  return message;
}

/** Why `name` cannot be used for a new data source, or null when it can. */
export function nameProblemFor(
  name: string,
  existing: ReadonlyArray<{ name: string }> | undefined,
  t: TFunction<'data'>,
): string | null {
  if (name.length > MAX_NAME_LENGTH) {
    return t('addData.nameTooLong', { max: formatInteger(MAX_NAME_LENGTH) });
  }
  if (existing?.some((d) => d.name === name)) return t('addData.nameTaken', { name });
  return null;
}

/** Mirrors the server's default `PYCARET_SYNTHETIC_MAX_ROWS`. */
export const SYNTHETIC_MAX_ROWS = 100_000;

/** `base`, or `base 2`, `base 3` ... the first name not taken yet. */
export function freeName(base: string, taken: ReadonlySet<string>): string {
  const clean = base.slice(0, MAX_NAME_LENGTH);
  if (!taken.has(clean)) return clean;
  for (let n = 2; ; n += 1) {
    const suffix = ` ${n}`;
    const candidate = clean.slice(0, MAX_NAME_LENGTH - suffix.length) + suffix;
    if (!taken.has(candidate)) return candidate;
  }
}

/** The server adds "(synthetic)" to a name that does not say it; mirror that for the preview. */
export function syntheticName(requested: string, sourceName: string): string {
  const base = requested.trim() || sourceName;
  const labelled = /synthetic|sint/i.test(base) ? base : `${base} (synthetic)`;
  return labelled.length > MAX_NAME_LENGTH
    ? `${labelled.slice(0, MAX_NAME_LENGTH - 12).trimEnd()} (synthetic)`
    : labelled;
}
