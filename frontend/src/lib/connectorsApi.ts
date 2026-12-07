import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";
import type { Connector, CreatedConnector } from "./connectorsLogic";

/** Admin client of the network connectors. Contract: backend/internal/api/connectors.go. */

/** A failed call: `code` is the server's stable error code (connector_limit, connector_offline, not_found, ...). */
export class ConnectorApiError extends Error {
  constructor(public code: string, public status: number) { super(code); }
}

async function http<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await authFetch(`${API_URL}${path}`, {
    method, cache: "no-store",
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let data: any = {};
  try { data = text ? JSON.parse(text) : {}; } catch { /* not JSON */ }
  if (!res.ok) throw new ConnectorApiError(String(data?.code || "request_failed"), res.status);
  return data as T;
}

const mock = async () => (await import("./mock/connectors-mock")).connectorsMock;
const enc = encodeURIComponent;

export interface ConnectorList { connectors: Connector[]; /** the platform can hand out the program itself */ download: boolean }

export const connectorsApi = {
  list: async (): Promise<ConnectorList> => {
    const r = MOCK ? await (await mock()).list() : await http<{ connectors?: Connector[]; download?: boolean }>("GET", "/connectors");
    return { connectors: r.connectors ?? [], download: !!r.download };
  },
  create: async (name: string): Promise<CreatedConnector> => (MOCK ? (await mock()).create(name) : http("POST", "/connectors", { name })),
  /** New credential through the open link (only while the connector is online). */
  rotate: async (id: string): Promise<Connector> => (MOCK ? (await mock()).rotate(id) : http("POST", `/connectors/${enc(id)}/rotate`)),
  /** A new one-time code: the old credential stops working at once. */
  token: async (id: string): Promise<CreatedConnector> => (MOCK ? (await mock()).token(id) : http("POST", `/connectors/${enc(id)}/token`)),
  revoke: async (id: string): Promise<Connector> => (MOCK ? (await mock()).revoke(id) : http("POST", `/connectors/${enc(id)}/revoke`)),
};
