import { MOCK } from "./config";
import { call } from "./api";
import { toInput, type RoutingDraft, type RoutingView, type Tier } from "./modelRoutingLogic";

const SAMPLE: RoutingView = {
  org: { tiers: {}, adaptive: null, adaptive_small: 0, order: [] },
  install: { tiers: { small: { ollama: "llama3.2:3b" } }, adaptive: false, adaptive_small: 1200, order: ["ollama", "openai"] },
  effective: { tiers: { small: { ollama: "llama3.2:3b" } }, adaptive: false, adaptive_small: 1200, order: ["ollama", "openai"] },
  departments: [], configured_providers: ["ollama", "openai"], default_provider: "ollama", can_edit: true,
};

/** Model routing of the organization. Contract: backend/internal/api/modelpolicy.go (written only by the platform administration). */
export const modelRoutingApi = {
  get: async (): Promise<RoutingView> => (MOCK ? SAMPLE : call<RoutingView>("GET", "/settings/model-routing")),
  save: async (d: RoutingDraft): Promise<RoutingView> => (MOCK ? SAMPLE : call<RoutingView>("PUT", "/settings/model-routing", toInput(d))),
  setDeptCap: async (office: string, tier: "" | Tier): Promise<RoutingView> =>
    (MOCK ? SAMPLE : call<RoutingView>("PUT", `/settings/model-routing/departments/${encodeURIComponent(office)}`, { max_tier: tier })),
};

/** Confirmation on screen of a destructive tool of an MCP app. Contract: backend/internal/api/mcp_confirm.go. */
export interface McpConfirmOutcome { status: "done" | "failed" | "rejected"; message: string }
export const mcpConfirmApi = {
  confirm: async (id: string): Promise<McpConfirmOutcome> => (MOCK ? { status: "done", message: "" } : call<McpConfirmOutcome>("POST", `/mcp-confirmations/${encodeURIComponent(id)}/confirm`, {})),
  reject: async (id: string): Promise<McpConfirmOutcome> => (MOCK ? { status: "rejected", message: "" } : call<McpConfirmOutcome>("POST", `/mcp-confirmations/${encodeURIComponent(id)}/reject`, {})),
};
