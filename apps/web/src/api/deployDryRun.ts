/** Dry-run predict: validate and score a payload against a deployment without recording anything. */

import { api } from './client';
import type { PredictResponse } from './endpoints';

export interface DryRunResponse extends PredictResponse {
  dry_run?: true;
  /** Input columns the model was not trained on: dropped, not an error. */
  ignored_columns?: string[];
  /** For a `columns` + `values` request: header -> model column. */
  column_mapping?: Record<string, string> | null;
  /** Trace id (W3C `traceparent` when sent, else the request id). Absent on a dry run; present on a real call. */
  trace_id?: string;
  reason_codes?: unknown;
  feature_lookup?: { found: number; missing: number; views?: unknown } | null;
}

export const deployDryRunApi = {
  /** Same route as a real prediction with `?dry_run=true`: no log row, counters, shadow copy or sampling. */
  dryRun: (endpointSlug: string, body: Record<string, unknown>, headers?: Record<string, string>) =>
    api
      .post<DryRunResponse>(`/deployments/${encodeURIComponent(endpointSlug)}/predict`, body, {
        params: { dry_run: 'true' },
        headers,
      })
      .then((r) => r.data),
};
