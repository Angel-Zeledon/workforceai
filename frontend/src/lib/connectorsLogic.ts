/**
 * Network connectors ("Conectores de tu red"): pure helpers of the admin screen. A connector is a small program the
 * company's IT runs INSIDE its network; it opens one outbound connection to the platform and relays MCP requests only to
 * the addresses written in its own file. Contract: backend/internal/api/connectors.go. No React, no network.
 */

export type ConnectorState = "waiting" | "online" | "offline" | "revoked";

export interface Connector {
  id: string;
  name: string;
  status: "pending" | "active" | "revoked";
  state: ConnectorState;
  online: boolean;
  version?: string;
  platform?: string;
  cred_hint?: string;
  created_at: string;
  enrolled_at?: string;
  last_seen_at?: string;
  enrol_expires_at?: string;
  revoked_at?: string;
}

/** What the admin gets exactly once, when a connector is created or a new code is issued. */
export interface CreatedConnector {
  connector: Connector;
  token: string;
  expires_at: string;
  server_url: string;
}

export const MAX_NAME = 80;

/** Name error code (the i18n key is `mcpnet.err.<code>`), undefined when fine. */
export function nameError(raw: string): "name_required" | "name_too_long" | undefined {
  const n = raw.trim().replace(/\s+/g, " ");
  if (!n) return "name_required";
  if ([...n].length > MAX_NAME) return "name_too_long";
  return undefined;
}

/** The address the connector program must use: the server's own answer, else the configured API base, else the page's. */
export function serverUrlOf(fromServer: string | undefined, apiUrl: string, origin: string): string {
  const pick = (fromServer || "").trim() || apiUrl.trim();
  if (/^https?:\/\//i.test(pick)) return pick.replace(/\/+$/, "");
  const path = pick.startsWith("/") ? pick : `/${pick}`;
  return `${origin.replace(/\/+$/, "")}${path}`.replace(/\/+$/, "");
}

export type InstallSystem = "linux" | "windows";

/** What the IT team pastes. `download` false: the platform has no copy of the program to hand out, so the first line is
 *  left out and the steps say the program must already be on the computer. */
export function installCommands(system: InstallSystem, server: string, token: string, download: boolean): string {
  const placeholder = "http://TU-SERVIDOR-MCP:PUERTO/RUTA";
  if (system === "windows") {
    const lines = [];
    if (download) lines.push(`Invoke-WebRequest "${server}/connector/download/connector-windows-amd64.exe" -OutFile connector.exe`);
    lines.push(`.\\connector.exe enrol --server "${server}" --token "${token}"`);
    lines.push(`.\\connector.exe allow add "${placeholder}"`);
    lines.push(`.\\connector.exe run`);
    return lines.join("\n");
  }
  const lines = [];
  if (download) {
    lines.push(`ARCH=$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/')`);
    lines.push(`curl -fsSL "${server}/connector/download/connector-linux-$ARCH" -o connector && chmod +x connector`);
  }
  lines.push(`./connector enrol --server "${server}" --token "${token}"`);
  lines.push(`./connector allow add "${placeholder}"`);
  lines.push(`./connector run`);
  return lines.join("\n");
}

/** Connectors that can carry a new connection: not revoked. A waiting one can be chosen (it is installed later). */
export const usableConnectors = (list: Connector[]): Connector[] => list.filter((c) => c.state !== "revoked");

/** The connector rotates its credential through the open link: only possible while it is online. */
export const canRotate = (c: Connector): boolean => c.state === "online";
/** A new code makes sense for one that is waiting, or is lost: anything not revoked. */
export const canReissue = (c: Connector): boolean => c.state !== "revoked";
export const canRevoke = (c: Connector): boolean => c.state !== "revoked";

/** Order: online first, then offline, waiting, revoked; newest first inside each. */
export function sortConnectors(list: Connector[]): Connector[] {
  const rank: Record<ConnectorState, number> = { online: 0, offline: 1, waiting: 2, revoked: 3 };
  return [...list].sort((a, b) => rank[a.state] - rank[b.state] || +new Date(b.created_at) - +new Date(a.created_at));
}

/** Stable code of a failed discovery/test through a connector -> its i18n key (mcpnet.discoverErr.*); null for any other code. */
export function connectorErrKey(code: string): string | null {
  switch (code) {
    case "connector_offline": return "mcpnet.discoverErr.offline";
    case "connector_not_allowed": return "mcpnet.discoverErr.notAllowed";
    case "connector_unreachable": return "mcpnet.discoverErr.unreachable";
    case "connector_timeout": return "mcpnet.discoverErr.timeout";
    case "connector_unknown": return "mcpnet.discoverErr.unknown";
    default: return null;
  }
}
