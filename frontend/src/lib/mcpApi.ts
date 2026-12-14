import { call } from "./api";
import type { ApiApp } from "./channelsApi";
import type { McpTool } from "./mcpLogic";

/** Contract: backend/internal/api/mcp_wire.go (docs/architecture/mcp-server.md). */
export interface McpSettings {
  endpoint: string; base_url: string; authorize_url: string; token_url: string; metadata_url: string; scopes: string[];
  tools: McpTool[]; apps: ApiApp[];
}

export const mcpApi = {
  settings: () => call<McpSettings>("GET", "/mcp-settings"),
  /** The company's switch for a tool. */
  setCompany: (tool: string, enabled: boolean) => call<{ tool: string; enabled: boolean }>("PUT", `/mcp-settings/tools/${encodeURIComponent(tool)}`, { enabled }),
  /** A department turns a tool off for its people (enabled=true goes back to inherit). */
  setOffice: (office: string, tool: string, enabled: boolean) =>
    call<{ tool: string; office_id: string; off: boolean }>("PUT", `/mcp-settings/offices/${encodeURIComponent(office)}/tools/${encodeURIComponent(tool)}`, { enabled }),
};
