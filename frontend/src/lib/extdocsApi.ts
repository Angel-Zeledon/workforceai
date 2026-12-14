import { MOCK } from "./config";
import { call } from "./api";
import type { ExtConfig, ExtDoc, ExtPerson, ExtProvider, ExtSource } from "./extdocsLogic";

/** Microsoft 365 and Google Drive read where they live. Contract: backend/internal/api/extdocs.go (/api/v1/extdocs).
 *  The secrets are write-only: they go up in a connect call and never come back. */

const blank = (provider: ExtProvider): ExtSource => ({ provider, connected: false, config: {}, syncing: false, indexed: 0, excluded_by_label: 0, labels: [] });

// the demo has no real company behind it: connecting works against this memory
const mock: Record<ExtProvider, ExtSource> = { m365: blank("m365"), google: blank("google") };
const mockGroups: Record<string, string[]> = {};
const now = () => new Date().toISOString();
const pair = () => [mock.m365, mock.google];

export const extdocsApi = {
  sources: async (): Promise<ExtSource[]> => (MOCK ? pair().map((s) => ({ ...s })) : (await call<{ sources: ExtSource[] }>("GET", "/extdocs/connections")).sources ?? []),
  connect: async (p: ExtProvider, body: Record<string, unknown>): Promise<ExtSource[]> => {
    if (MOCK) {
      const config: ExtConfig = { tenant_id: body.tenant_id as string | undefined, client_id: body.client_id as string | undefined, site_ids: body.site_ids as string[] | undefined,
        drive_ids: body.drive_ids as string[] | undefined, sync_user: body.sync_user as string | undefined, domain: body.domain as string | undefined, label_ids: body.label_ids as string[] | undefined };
      mock[p] = { ...mock[p], connected: true, config, last_sync: now(), last_error: "", indexed: 128, excluded_by_label: 3, labels: [{ id: "confidencial", count: 3, allowed: false }] };
      return pair().map((s) => ({ ...s }));
    }
    return (await call<{ sources: ExtSource[] }>("PUT", `/extdocs/${p}/connection`, body)).sources ?? [];
  },
  disconnect: async (p: ExtProvider): Promise<ExtSource[]> => {
    if (MOCK) { mock[p] = blank(p); return pair().map((s) => ({ ...s })); }
    return (await call<{ sources: ExtSource[] }>("DELETE", `/extdocs/${p}/connection`)).sources ?? [];
  },
  sync: async (p: ExtProvider): Promise<void> => {
    if (MOCK) { mock[p] = { ...mock[p], last_sync: now() }; return; }
    await call("POST", `/extdocs/${p}/sync`);
  },
  setLabels: async (p: ExtProvider, allowed: string[]): Promise<ExtSource[]> => {
    if (MOCK) {
      mock[p] = { ...mock[p], labels: mock[p].labels.map((l) => ({ ...l, allowed: allowed.includes(l.id) })) };
      return pair().map((s) => ({ ...s }));
    }
    return (await call<{ sources: ExtSource[] }>("PUT", `/extdocs/${p}/labels`, { allowed })).sources ?? [];
  },
  groups: async (p: ExtProvider, office: string): Promise<string[]> => {
    if (MOCK) return mockGroups[`${p}/${office}`] ?? [];
    return (await call<{ groups: string[] }>("GET", `/extdocs/${p}/offices/${encodeURIComponent(office)}/groups`)).groups ?? [];
  },
  setGroups: async (p: ExtProvider, office: string, groups: string[]): Promise<string[]> => {
    if (MOCK) { mockGroups[`${p}/${office}`] = groups; return groups; }
    return (await call<{ groups: string[] }>("PUT", `/extdocs/${p}/offices/${encodeURIComponent(office)}/groups`, { groups })).groups ?? [];
  },
  /** The sources that offer a personal account, and whether this person connected theirs. */
  me: async (): Promise<ExtPerson[]> => (MOCK ? [] : (await call<{ sources: ExtPerson[] }>("GET", "/extdocs/me")).sources ?? []),
  /** The address of the source's consent screen; the browser goes there and comes back to the Archivos screen. */
  meStart: async (p: ExtProvider): Promise<string> => (MOCK ? "" : (await call<{ url: string }>("POST", `/extdocs/me/${p}/start`)).url),
  meOff: async (p: ExtProvider): Promise<ExtPerson[]> => (MOCK ? [] : (await call<{ sources: ExtPerson[] }>("DELETE", `/extdocs/me/${p}`)).sources ?? []),
  /** What the person can open in the connected sources: the newest, or what matches the words. */
  documents: async (q = ""): Promise<{ connected: boolean; documents: ExtDoc[] }> => {
    if (MOCK) return { connected: false, documents: [] };
    const r = await call<{ connected: boolean; documents: Array<{ provider: ExtProvider; doc_id: string; name: string; link: string; snippet?: string; modified?: string }> }>(
      "GET", `/extdocs/documents${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`);
    return { connected: !!r.connected, documents: (r.documents ?? []).map((d) => ({ provider: d.provider, doc_id: d.doc_id, name: d.name, link: d.link, snippet: d.snippet ?? "", modified: d.modified ?? "" })) };
  },
};
