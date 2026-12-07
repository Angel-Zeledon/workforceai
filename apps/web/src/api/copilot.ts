/** Copilot: "describe what you want to predict" (advisory proposal, nothing runs). */
import { api } from '@/api/client';

export type CopilotSource = 'llm' | 'rules';

export interface CopilotDrop {
  column: string;
  reason: string;
  /** `id_like` | `constant` | `leakage` when the data itself says so. */
  reason_code: string | null;
  kind: string;
  source: CopilotSource | 'both';
}

export interface CopilotTemplate {
  id: string;
  title: string;
  task: string;
  overlap_pct: number;
  reason: string | null;
}

export interface CopilotProposal {
  task: string | null;
  target: string | null;
  drop_columns: CopilotDrop[];
  template: CopilotTemplate | null;
  pipeline_name: string;
  steps: Array<{ id: string; type: string; columns: string[]; params: Record<string, unknown>; enabled: boolean }>;
  model_selection: Record<string, unknown>;
}

export interface CopilotResponse {
  /** Null when the assistant failed: nothing to accept or reject. */
  consultation_id: string | null;
  source: CopilotSource;
  note: 'no_llm' | 'llm_failed' | null;
  field_sources: Record<'task' | 'target' | 'template', CopilotSource | null>;
  columns: string[];
  proposal: CopilotProposal;
  suggested_action: string;
  reasoning_summary: string;
  risk_flags: string[];
}

export const copilotApi = {
  propose: (body: {
    workspace_id: string;
    data_source_id: string;
    goal: string;
    include_sample: boolean;
  }) => api.post<CopilotResponse>('/llm/copilot-propose', body).then((r) => r.data),
  /** Audit only (the pipeline is created through the normal route). */
  decide: (consultationId: string, decision: 'accepted' | 'rejected') =>
    api
      .post(`/llm/consultations/${consultationId}/decision`, { decision })
      .then((r) => r.data),
};
