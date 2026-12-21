import { MOCK } from "./config";
import { call } from "./api";
import { toInput, type AccessRule, type RoutingDraft, type RoutingView, type Tier } from "./modelRoutingLogic";

const SAMPLE: RoutingView = {
  org: { tiers: {}, adaptive: null, adaptive_small: 0, order: [] },
  install: { tiers: { small: { ollama: "llama3.2:3b" } }, adaptive: false, adaptive_small: 1200, order: ["ollama", "openai"] },
  effective: { tiers: { small: { ollama: "llama3.2:3b" } }, adaptive: false, adaptive_small: 1200, order: ["ollama", "openai"] },
  departments: [
    { office_id: "legal", name: "Legal", parent_id: "", own: "", effective: "", access: { mode: "local" }, access_effective: [{ mode: "local" }], access_from: "legal", available_models: ["ollama/llama3.2:3b"] },
    { office_id: "ventas", name: "Ventas", parent_id: "", own: "", effective: "", access: { mode: "all" }, access_effective: [], available_models: ["ollama/llama3.2:3b", "openai/gpt-4.1-mini"] },
  ],
  models: [
    { id: "ollama/llama3.2:3b", label: "llama3.2:3b", provider: "ollama", provider_label: "Ollama", model: "llama3.2:3b", local: true },
    { id: "openai/gpt-4.1-mini", label: "gpt-4.1-mini", provider: "openai", provider_label: "OpenAI", model: "gpt-4.1-mini", local: false },
  ],
  configured_providers: ["ollama", "openai"], default_provider: "ollama", can_edit: true,
};

/** Model routing of the organization. Contract: backend/internal/api/modelpolicy.go (written only by the platform administration). */
export const modelRoutingApi = {
  get: async (): Promise<RoutingView> => (MOCK ? SAMPLE : call<RoutingView>("GET", "/settings/model-routing")),
  save: async (d: RoutingDraft): Promise<RoutingView> => (MOCK ? SAMPLE : call<RoutingView>("PUT", "/settings/model-routing", toInput(d))),
  setDeptCap: async (office: string, tier: "" | Tier): Promise<RoutingView> =>
    (MOCK ? SAMPLE : call<RoutingView>("PUT", `/settings/model-routing/departments/${encodeURIComponent(office)}`, { max_tier: tier })),
  /** Which models the accounts of a department may use. */
  setDeptAccess: async (office: string, rule: AccessRule): Promise<RoutingView> =>
    (MOCK ? SAMPLE : call<RoutingView>("PUT", `/settings/model-routing/departments/${encodeURIComponent(office)}/access`, rule)),
};

/** Confirmation on screen of a destructive tool of an MCP app. Contract: backend/internal/api/mcp_confirm.go. */
export interface McpConfirmOutcome { status: "done" | "failed" | "rejected"; message: string }
export const mcpConfirmApi = {
  confirm: async (id: string): Promise<McpConfirmOutcome> => (MOCK ? { status: "done", message: "" } : call<McpConfirmOutcome>("POST", `/mcp-confirmations/${encodeURIComponent(id)}/confirm`, {})),
  reject: async (id: string): Promise<McpConfirmOutcome> => (MOCK ? { status: "rejected", message: "" } : call<McpConfirmOutcome>("POST", `/mcp-confirmations/${encodeURIComponent(id)}/reject`, {})),
};
