/** `GET /data-sources/:id/doctor`: what is wrong with a dataset before training. */
import { api } from './client';

export interface DoctorFix {
  action: string;
  params: Record<string, unknown>;
}

export type DoctorSeverity = 'blocker' | 'warning' | 'info';

export interface DoctorFinding {
  /** Stable identity (`code:columns`); what a dismissal refers to. */
  key: string;
  code: string;
  severity: DoctorSeverity;
  columns: string[];
  columns_total: number;
  params: Record<string, unknown>;
  /** English fallback; the web renders its own text from `code` + `params`. */
  message: string;
  why: string;
  fixes: DoctorFix[];
  dismissed: { reason: string; at: string } | null;
}

export interface DoctorReport {
  data_source_id: string;
  target: string | null;
  task: string | null;
  rows: number;
  rows_used: number;
  columns: number;
  columns_used: number;
  sampled: boolean;
  truncated: boolean;
  skipped: string[];
  elapsed_ms: number;
  cached: boolean;
  version: number;
  /** Open (not dismissed) findings per severity. */
  counts: Record<DoctorSeverity, number>;
  findings: DoctorFinding[];
}

export const doctorApi = {
  check: (dataSourceId: string, target?: string | null, task?: string | null) =>
    api
      .get<DoctorReport>(`/data-sources/${dataSourceId}/doctor`, {
        params: {
          ...(target ? { target_column: target } : {}),
          ...(task ? { task } : {}),
        },
      })
      .then((r) => r.data),
  dismiss: (dataSourceId: string, key: string, reason: string) =>
    api
      .post<{ key: string; reason: string }>(`/data-sources/${dataSourceId}/doctor/dismissals`, {
        key,
        reason,
      })
      .then((r) => r.data),
  restore: (dataSourceId: string, key: string) =>
    api.delete(`/data-sources/${dataSourceId}/doctor/dismissals`, { params: { key } }).then(() => undefined),
};

export const doctorKey = (dataSourceId: string | null | undefined, target?: string | null, task?: string | null) =>
  ['data-sources', dataSourceId, 'doctor', target ?? null, task ?? null] as const;
