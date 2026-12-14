// Logic of the «Conectar por MCP» card (backend/internal/mcpserver, docs/architecture/mcp-server.md): how a client is
// pointed at the server, how the tools are grouped and what each class of risk is called. No React here.

export type McpRisk = "READ" | "DRAFT" | "WRITE" | "DESTRUCTIVE";

export interface McpTool {
  name: string; title: string; description: string; risk: McpRisk; scope: string; domain: string; read_only: boolean;
  default_on: boolean; company_on: boolean; offices_off: string[];
}

export const MCP_RISK_ORDER: McpRisk[] = ["READ", "DRAFT", "WRITE", "DESTRUCTIVE"];
export const MCP_SCOPES = ["mcp:read", "mcp:draft", "mcp:write"] as const;

/** Tools grouped by domain, in the order the domains first appear; inside a group, by class of risk and then by name. */
export function groupTools(tools: McpTool[]): { domain: string; tools: McpTool[] }[] {
  const order: string[] = [];
  const by = new Map<string, McpTool[]>();
  for (const t of tools) {
    if (!by.has(t.domain)) { by.set(t.domain, []); order.push(t.domain); }
    by.get(t.domain)!.push(t);
  }
  return order.map((domain) => ({
    domain,
    tools: by.get(domain)!.slice().sort((a, b) => MCP_RISK_ORDER.indexOf(a.risk) - MCP_RISK_ORDER.indexOf(b.risk) || a.name.localeCompare(b.name)),
  }));
}

/** How many tools of each class are on for the whole company. */
export function countOn(tools: McpTool[]): Record<McpRisk, number> {
  const out: Record<McpRisk, number> = { READ: 0, DRAFT: 0, WRITE: 0, DESTRUCTIVE: 0 };
  for (const t of tools) if (t.company_on) out[t.risk]++;
  return out;
}

/** The scopes an app needs for a level: write includes draft and read. */
export function scopesForLevel(level: "read" | "draft" | "write"): string[] {
  return [`mcp:${level}`];
}

/** Level of an app from its scopes (the highest MCP scope it holds). */
export function levelOf(scopes: string[]): "read" | "draft" | "write" | null {
  if (scopes.includes("mcp:write")) return "write";
  if (scopes.includes("mcp:draft")) return "draft";
  if (scopes.includes("mcp:read")) return "read";
  return null;
}

export interface McpSnippets { claudeDesktop: string; cursor: string; own: string }

/** Configuration to paste in each client. «TU_CLAVE» and the e-mail are placeholders the administrator replaces. */
export function snippets(endpoint: string): McpSnippets {
  return {
    claudeDesktop: JSON.stringify({ mcpServers: { "mymlflow-office": { command: "npx", args: ["-y", "mcp-remote", endpoint] } } }, null, 2),
    cursor: JSON.stringify({ mcpServers: { "mymlflow-office": { url: endpoint, headers: { Authorization: "Bearer TU_CLAVE", "X-On-Behalf-Of": "persona@tuempresa.com" } } } }, null, 2),
    own: [
      `curl -s ${endpoint} \\`,
      `  -H "Authorization: Bearer TU_CLAVE" \\`,
      `  -H "X-On-Behalf-Of: persona@tuempresa.com" \\`,
      `  -H "Content-Type: application/json" -H "Accept: application/json" \\`,
      `  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'`,
    ].join("\n"),
  };
}

/** True when the address is one an MCP client can reach (https, or http on the same machine). */
export function endpointLooksUsable(endpoint: string): boolean {
  try {
    const u = new URL(endpoint);
    return u.protocol === "https:" || (u.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname));
  } catch {
    return false;
  }
}
