/** Send a deployment's scored list to HubSpot, Klaviyo, Shopify or WooCommerce, and follow each push. */
import { api } from '@/api/client';

export interface CrmPushCounts {
  rows_read: number;
  /** Left out because they are on the opt-out list. */
  opted_out: number;
  control: number;
  skipped: number;
  to_write: number;
  written?: number | null;
  failed?: number | null;
  /** People who opted out after being written: both fields emptied at the destination. */
  cleared?: number;
  /** People the destination itself refused on purpose (unsubscribed in Klaviyo). */
  suppressed_at_destination?: number;
  clear_failed?: number;
  unsure?: number;
  progress?: { done: number; total: number };
}

export interface CrmPushSampleRow {
  id: string;
  score: string | null;
  decision: string | null;
}

export type CrmPushWarning =
  | 'no_action_rule'
  | 'control_group_suggested'
  | 'control_group_used_before'
  | 'no_reason_codes';

export interface CrmPushPreview {
  dry_run: boolean;
  run_id: string | null;
  status?: string;
  counts: CrmPushCounts;
  sample: CrmPushSampleRow[];
  warnings: string[];
  fields: { score: string; decision: string; reasons?: string | null };
  control_pct: number;
  suggested_control_pct: number;
  has_rule: boolean;
  max_people: number;
}

export type CrmPushStatus =
  | 'queued'
  | 'running'
  | 'cancelling'
  | 'succeeded'
  | 'partial'
  | 'failed'
  | 'cancelled';

export interface CrmPushRun {
  id: string;
  kind: string;
  target: string;
  connection_id: string | null;
  status: CrmPushStatus;
  fields: { score: string; decision: string } | null;
  control_pct: number;
  counts: CrmPushCounts | null;
  errors: { id?: string; error: string; field?: string }[] | null;
  error_code: string | null;
  created_at: string | null;
  finished_at: string | null;
}

export interface CrmPushBody {
  connection_id: string;
  data_source_id: string;
  target: string;
  id_column: string;
  id_property?: 'email' | null;
  control_pct: number;
  dry_run: boolean;
  /** Also write the reasons of a 'no' to this field (reason codes on). */
  reasons_field?: string;
  confirm_write?: number;
}

export const CRM_KINDS = ['hubspot', 'klaviyo', 'shopify', 'woocommerce'] as const;

/** What the destination calls the people: HubSpot contacts, store customers. */
export const crmTarget = (kind: string): string => (kind === 'hubspot' ? 'contacts' : kind === 'klaviyo' ? 'profiles' : 'customers');

export const isLive = (s: CrmPushStatus): boolean =>
  s === 'queued' || s === 'running' || s === 'cancelling';

export const crmPushApi = {
  /** Stops a push: at once while it waits, after the current batch while it runs. */
  cancel: (deploymentId: string, runId: string) =>
    api
      .post<{ id: string; status: CrmPushStatus }>(`/deployments/${deploymentId}/crm-pushes/${runId}/cancel`)
      .then((r) => r.data),
  send: (deploymentId: string, body: CrmPushBody) =>
    api.post<CrmPushPreview>(`/deployments/${deploymentId}/crm-push`, body).then((r) => r.data),
  list: (deploymentId: string) =>
    api.get<{ runs: CrmPushRun[] }>(`/deployments/${deploymentId}/crm-pushes`).then((r) => r.data.runs),
};
