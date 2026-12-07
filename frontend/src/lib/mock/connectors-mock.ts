import type { Connector, CreatedConnector } from "../connectorsLogic";
import { ConnectorApiError } from "../connectorsApi";

/** Demo data of the network connectors: one online (the demo company's ERP), one waiting for its installation. */
let seq = 2;
const now = () => new Date().toISOString();
const ago = (min: number) => new Date(Date.now() - min * 60_000).toISOString();

let rows: Connector[] = [
  { id: "cn_demo1", name: "Sede central", status: "active", state: "online", online: true, version: "1.0.0", platform: "linux/amd64", cred_hint: "f3a9",
    created_at: ago(60 * 24 * 12), enrolled_at: ago(60 * 24 * 12), last_seen_at: ago(0) },
  { id: "cn_demo2", name: "Planta Monterrey", status: "pending", state: "waiting", online: false, created_at: ago(30),
    enrol_expires_at: new Date(Date.now() + 23 * 3600_000).toISOString() },
];

const find = (id: string) => {
  const c = rows.find((r) => r.id === id);
  if (!c) throw new ConnectorApiError("not_found", 404);
  return c;
};
const token = () => "wfc_enrol_" + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
const created = (c: Connector): CreatedConnector => ({ connector: { ...c }, token: token(), expires_at: new Date(Date.now() + 24 * 3600_000).toISOString(), server_url: "https://app.example.com/api/v1" });

export const connectorsMock = {
  async list() { return { connectors: rows.map((r) => ({ ...r })), download: true }; },
  async create(name: string): Promise<CreatedConnector> {
    const c: Connector = { id: `cn_demo${++seq}`, name: name.trim(), status: "pending", state: "waiting", online: false, created_at: now(),
      enrol_expires_at: new Date(Date.now() + 24 * 3600_000).toISOString() };
    rows = [...rows, c];
    return created(c);
  },
  async rotate(id: string): Promise<Connector> {
    const c = find(id);
    if (c.state !== "online") throw new ConnectorApiError("connector_offline", 409);
    c.cred_hint = Math.random().toString(16).slice(2, 6);
    return { ...c };
  },
  async token(id: string): Promise<CreatedConnector> {
    const c = find(id);
    if (c.state === "revoked") throw new ConnectorApiError("conflict", 409);
    Object.assign(c, { status: "pending", state: "waiting", online: false, cred_hint: undefined, version: undefined, platform: undefined });
    return created(c);
  },
  async revoke(id: string): Promise<Connector> {
    const c = find(id);
    Object.assign(c, { status: "revoked", state: "revoked", online: false, revoked_at: now() });
    return { ...c };
  },
};
