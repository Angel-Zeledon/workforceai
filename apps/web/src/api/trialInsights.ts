/** Stored per-trial facts: compute-agent files, explainability record, fairness summary, fairness check history. */
import { api } from './client';
import { fetchFile } from './downloads';

export interface AgentArtifact {
  id: string;
  kind: string;
  status: 'quarantined' | 'verified' | 'rejected' | 'unverified' | string;
  size_bytes: number;
  sha256: string | null;
  detail: string | null;
  created_at: string | null;
}

export interface TrialExplain {
  status: 'ok' | 'failed' | 'skipped' | string;
  importance?: Array<{ column: string; mean: number; std: number }>;
  overfit?: Record<string, unknown> | null;
  shap?: unknown;
  shap_names?: string;
  reason?: string | null;
}

export interface FairnessSummaryAttr {
  column: string | null;
  kind?: string | null;
  status?: string | null;
  overall?: string | null;
  reference_group?: string | null;
  min_air?: number | null;
  max_approval_difference?: number | null;
  flags?: Array<Record<string, unknown>>;
  is_model_input?: boolean;
}

export interface FairnessSummary {
  schema: string;
  schema_version: number;
  generated_at: string;
  model: { trial_id: string; run_id: string; task: string | null; target: string | null };
  status: 'flag' | 'inconclusive' | 'ok' | 'insufficient' | 'not_assessed' | string;
  assessments: {
    group_parity: { computed_at?: string | null; rows_scored?: number | null; attributes: FairnessSummaryAttr[] } | null;
    decision_level: {
      computed_at?: string | null;
      status?: string | null;
      rows_scored?: number | null;
      cutoff?: { threshold?: number | null; source?: string | null };
      attributes: FairnessSummaryAttr[];
    } | null;
    monitoring: {
      latest_check_at: string | null;
      status: string;
      checks_stored: number;
      history: Array<{ at: string | null; status: string; n_flags: number }>;
    } | null;
  };
  flags: Array<Record<string, unknown>>;
  advisory: string[];
  limitations: string[];
}

export interface FairnessCheckRow {
  id: string;
  deployment_id: string;
  source: string;
  status: string;
  rows_scored: number | null;
  flags: unknown[];
  new_flags: unknown[];
  created_at: string | null;
}

const enc = encodeURIComponent;

export const trialInsightsApi = {
  agentArtifacts: (runId: string, trialId: string) =>
    api.get<AgentArtifact[]>(`/runs/${enc(runId)}/trials/${enc(trialId)}/agent-artifacts`).then((r) => r.data),
  downloadArtifact: (runId: string, trialId: string, artifactId: string) =>
    fetchFile(`/runs/${enc(runId)}/trials/${enc(trialId)}/agent-artifacts/${enc(artifactId)}/download`).then((f) => f.blob),
  /** `null` when nothing was computed for the trial (404). */
  explain: (trialId: string) =>
    api
      .get<TrialExplain>(`/trials/${enc(trialId)}/explain`)
      .then((r) => r.data)
      .catch((e: { response?: { status?: number } }) => {
        if (e?.response?.status === 404) return null;
        throw e;
      }),
  fairnessSummary: (runId: string, trialId: string) =>
    api.get<FairnessSummary>(`/runs/${enc(runId)}/trials/${enc(trialId)}/fairness/summary`).then((r) => r.data),
  fairnessChecks: (deploymentId: string, limit: number, offset: number) =>
    api
      .get<{ items: FairnessCheckRow[]; total: number }>(`/deployments/${enc(deploymentId)}/fairness-checks`, {
        params: { limit, offset },
      })
      .then((r) => r.data),
};
