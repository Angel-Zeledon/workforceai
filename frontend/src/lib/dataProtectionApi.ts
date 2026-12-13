import { call } from "./api";
import { MOCK } from "./config";
import { emptyGuard, readGuard, type Channel, type ChannelKind, type CompanyFigures, type GuardSettings, type HoldingPolicy } from "./dataProtectionLogic";

/** Contracts: backend/internal/api/dataguard.go, holding.go and channels.go. The server decides who may do what and what
 *  applies; the screens only show it. In the demo (MOCK) nothing leaves the browser. */

// ---- data guard and own key ----

export interface GuardView { settings: GuardSettings; effective: { zero_retention_required: boolean; data_regions?: string[] }; providers: string[]; regions: string[] }
export interface OfficeZdr { office_id: string; own: boolean; required: boolean; inherited_from?: string; inherited_from_name?: string }
export interface ByokView { enabled: boolean; kinds: string[]; config?: { kms_kind: string; key_ref: string; status: "active" | "revoked"; enabled_at: string; revoked_at?: string; revoke_note?: string } }

const REGIONS = ["us", "ca", "mx", "br", "latam", "eu", "uk", "ch", "ae", "in", "apac", "jp", "au"];
let demoGuard = emptyGuard();

const readView = (raw: unknown): GuardView => {
  const r = (raw ?? {}) as Partial<GuardView>;
  return { settings: readGuard(r.settings), effective: r.effective ?? { zero_retention_required: false }, providers: r.providers ?? [], regions: r.regions ?? REGIONS };
};

export const guardApi = {
  get: async (): Promise<GuardView> => (MOCK ? readView({ settings: demoGuard, effective: { zero_retention_required: demoGuard.zero_retention_required }, regions: REGIONS }) : readView(await call("GET", "/settings/data-guard"))),
  put: async (s: GuardSettings): Promise<GuardView> => {
    if (MOCK) { demoGuard = s; return guardApi.get(); }
    return readView(await call("PUT", "/settings/data-guard", s));
  },
  office: async (id: string): Promise<OfficeZdr> => (MOCK ? { office_id: id, own: false, required: false } : call<OfficeZdr>("GET", `/offices/${encodeURIComponent(id)}/zero-retention`)),
  setOffice: async (id: string, required: boolean): Promise<OfficeZdr> => (MOCK ? { office_id: id, own: required, required } : call<OfficeZdr>("PUT", `/offices/${encodeURIComponent(id)}/zero-retention`, { required })),
  byok: async (): Promise<ByokView> => (MOCK ? { enabled: false, kinds: [] } : call<ByokView>("GET", "/settings/byok")),
  byokEnable: (kind: string, key_ref: string) => call<ByokView>("POST", "/settings/byok/enable", { kind, key_ref }),
  byokRevoke: (note: string) => call<ByokView>("POST", "/settings/byok/revoke", { note }),
  byokRestore: () => call<ByokView>("POST", "/settings/byok/restore"),
};

// ---- holding ----

export interface Holding { id: string; name: string; created_at: string }
export interface HoldingMine { directing: Holding[]; company: Holding | null }
export interface HoldingFigures { holding: Holding; companies: CompanyFigures[]; totals: { companies: number; agents: number; month_spend_usd: number; tasks: number; legal_holds: number; zero_retention_companies: number; companies_with_region: number; companies_with_own_key: number; external_agents: number; compliant_companies: number }; policy: HoldingPolicy }
export interface HoldingTemplate { id: string; name: string; created_at: string; retired_at?: string }
export interface SwitchGroup { holding: Holding; director: boolean; companies: { org_id: string; role: string; current: boolean; can_switch: boolean }[] }

const hp = (id: string) => `/holding/${encodeURIComponent(id)}`;

export const holdingApi = {
  mine: async (): Promise<HoldingMine> => (MOCK ? { directing: [], company: null } : call<HoldingMine>("GET", "/holding/mine")),
  create: (name: string) => call<Holding>("POST", "/holding", { name }),
  code: (id: string) => call<{ code: string; expires_at: string }>("POST", `${hp(id)}/codes`),
  join: (code: string) => call<Holding>("POST", "/holding/join", { code }),
  leave: () => call("POST", "/holding/leave"),
  expel: (id: string, org: string) => call("DELETE", `${hp(id)}/companies/${encodeURIComponent(org)}`),
  figures: (id: string) => call<HoldingFigures>("GET", `${hp(id)}/figures`),
  policy: (id: string) => call<HoldingPolicy>("GET", `${hp(id)}/policy`),
  setPolicy: (id: string, p: HoldingPolicy) => call<HoldingPolicy>("PUT", `${hp(id)}/policy`, p),
  directors: (id: string) => call<{ directors: string[] }>("GET", `${hp(id)}/directors`),
  addDirector: (id: string, email: string) => call("POST", `${hp(id)}/directors`, { email }),
  templates: (id: string) => call<{ templates: HoldingTemplate[] }>("GET", `${hp(id)}/templates`),
  share: (id: string, name: string, template: string) => call("POST", `${hp(id)}/templates`, { name, template: JSON.parse(template) }),
  retire: (id: string, tid: string) => call("DELETE", `${hp(id)}/templates/${encodeURIComponent(tid)}`),
  offers: async (): Promise<{ templates: HoldingTemplate[] }> => (MOCK ? { templates: [] } : call("GET", "/holding/offers")),
  receive: (tid: string) => call<{ id: string; created: boolean }>("POST", `/holding/offers/${encodeURIComponent(tid)}/receive`),
  switcher: async (): Promise<{ groups: SwitchGroup[] }> => (MOCK ? { groups: [] } : call("GET", "/holding/switcher")),
};

// ---- entry channels ----

export interface ChannelSecrets { token: string; address?: string }
export interface NewChannel { kind: ChannelKind; name: string; office_id?: string; allowed_origins?: string[]; allowed_senders?: string[]; daily_limit?: number }

export const channelsApi = {
  list: async (): Promise<{ channels: Channel[]; inbound_domain: string; widget: boolean }> => (MOCK ? { channels: [], inbound_domain: "", widget: false } : call("GET", "/channels")),
  create: (c: NewChannel) => call<{ channel: Channel; secrets: ChannelSecrets; webhook_path?: string }>("POST", "/channels", c),
  revoke: (id: string) => call("DELETE", `/channels/${encodeURIComponent(id)}`),
};
