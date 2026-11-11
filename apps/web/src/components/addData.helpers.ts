import axios from 'axios';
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

/** Turn an upload failure into a plain-language message. */
export function uploadErrorMessage(err: unknown, format: UploadFormat | null): string {
  const message = errorMessage(err);
  const status = axios.isAxiosError(err) ? err.response?.status : undefined;
  if (format === 'excel' && (status === 422 || /openpyxl|xlrd|optional dependency/i.test(message))) {
    return "Excel support isn't installed on this server. Ask an administrator to install the excel extra (pycaret-server[excel]).";
  }
  if (format === 'parquet' && (status === 422 || /pyarrow|fastparquet|optional dependency/i.test(message))) {
    return "Parquet support isn't installed on this server. Ask an administrator to install the parquet extra (pycaret-server[parquet]).";
  }
  if (status === 413) return message;
  return message;
}

