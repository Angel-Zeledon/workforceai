import { call } from "./api";
import type { BulkAnswer, BulkRequest } from "./agentBulkLogic";

/** Contract: backend/internal/api/agent_bulk.go and agent_clone.go (P7). Not available in the demo. */
export interface CloneAnswer { agent: { id: string; name: string }; cloned_from: string; skipped: { what: string; item?: string; reason: string }[] }

export const agentBulkApi = {
  run: (b: BulkRequest) => call<BulkAnswer>("POST", "/agents/bulk", b),
  clone: (id: string, b: { name?: string; office_id?: string }) => call<CloneAnswer>("POST", `/agents/${encodeURIComponent(id)}/clone`, b),
};
