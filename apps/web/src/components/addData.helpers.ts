import { errorMessage } from '@/api/client';

export type UploadFormat = 'csv' | 'excel' | 'parquet';

export const ACCEPTED_EXTENSIONS = ['.csv', '.xlsx', '.xls', '.parquet'];

/** Pick the upload format from a file name, or null when unsupported. */
export function formatForFile(fileName: string): UploadFormat | null {
  const lower = fileName.toLowerCase();
  if (lower.endsWith('.csv')) return 'csv';
  if (lower.endsWith('.xlsx') || lower.endsWith('.xls')) return 'excel';
  if (lower.endsWith('.parquet')) return 'parquet';
  return null;
}

/** Mirrors the server's upload cap (`_MAX_UPLOAD_BYTES` in api/data_sources.py). */
export const MAX_UPLOAD_BYTES = 64 * 1024 * 1024;

/** Message when `file` is over the server limit, otherwise null. */
export function sizeError(file: File): string | null {
  if (file.size <= MAX_UPLOAD_BYTES) return null;
  const mb = (file.size / 1024 / 1024).toFixed(1);
  return `"${file.name}" is ${mb} MB; the server accepts files up to ${MAX_UPLOAD_BYTES / 1024 / 1024} MB.`;
}

// pandas names the missing package when an optional reader is not installed.
const EXCEL_MISSING = /Missing optional dependency|No module named|ImportError/i;
const PARQUET_MISSING = /Unable to find a usable engine|Missing optional dependency|No module named|ImportError/i;

/** Turn an upload failure into a plain-language message. */
export function uploadErrorMessage(err: unknown, format: UploadFormat | null): string {
  const message = errorMessage(err);
  if (format === 'excel' && EXCEL_MISSING.test(message)) {
    return "Excel support isn't installed on this server. Ask an administrator to install the excel extra (pycaret-server[excel]).";
  }
  if (format === 'parquet' && PARQUET_MISSING.test(message)) {
    return "Parquet support isn't installed on this server. Ask an administrator to install the parquet extra (pycaret-server[parquet]).";
  }
  return message;
}
