/** Client of the capabilities of the agents (backend/internal/api/capabilities.go). */
import { call } from "./api";
import { getLocale } from "./i18n-core";
import type { BulkRow, CapEntry, CapItem, CapKind } from "./capabilitiesLogic";

export type { BulkRow, CapEntry, CapItem, CapKind } from "./capabilitiesLogic";

const enc = encodeURIComponent;
const lang = () => enc(getLocale());

export interface CapRule { scope: string; rule: { ref: { kind: CapKind; id: string }; mode: "forbid" | "off" | "on"; reason?: string }; by: string; at: string }

export const capabilitiesApi = {
  agent: (id: string, loc?: string) => call<{ profession: string; items: CapItem[] }>("GET", `/agents/${enc(id)}/capabilities?lang=${loc ? enc(loc) : lang()}`),
  setAgent: (id: string, kind: CapKind, item: string, mode: "off" | "on" | "default") =>
    call<{ profession: string; items: CapItem[] }>("PUT", `/agents/${enc(id)}/capabilities?lang=${lang()}`, { kind, id: item, mode }),
  office: (id: string) => call<{ rules: CapRule[] }>("GET", `/offices/${enc(id)}/capabilities`),
  setOffice: (id: string, kind: CapKind, item: string, mode: "forbid" | "off" | "on" | "default", reason = "") =>
    call<{ rules: CapRule[] }>("PUT", `/offices/${enc(id)}/capabilities`, { kind, id: item, mode, reason }),
  bulk: (id: string) => call<{ agents: BulkRow[] }>("GET", `/offices/${enc(id)}/capabilities/agents`),
  company: () => call<{ rules: CapRule[] }>("GET", "/capabilities/company"),
  setCompany: (kind: CapKind, item: string, mode: "forbid" | "off" | "on" | "default", reason = "") =>
    call<{ rules: CapRule[] }>("PUT", "/capabilities/company", { kind, id: item, mode, reason }),
  catalog: (q = "", profession = "", kind = "", loc?: string) =>
    call<{ entries: CapEntry[]; professions: string[] }>("GET", `/capabilities/catalog?lang=${loc ? enc(loc) : lang()}&q=${enc(q)}&profession=${enc(profession)}&kind=${enc(kind)}`),
  add: (id: string, body: { label: string; base_url: string; office_id: string; secret?: string }) =>
    call<{ id: string }>("POST", `/capabilities/catalog/${enc(id)}/add`, body),
};
