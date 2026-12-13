import { call } from "./api";
import { MOCK } from "./config";

/** Event triggers of a department. Contract: backend/internal/api/triggers.go. The server decides who sees them
 *  (the leader of the department and direction; everyone else gets "not found"). */
export type TriggerKind = "webhook" | "connector_event" | "folder" | "schedule";
export const TRIGGER_KINDS: TriggerKind[] = ["webhook", "connector_event", "folder", "schedule"];

export interface Trigger {
  id: string;
  office_id: string;
  name: string;
  kind: TriggerKind;
  instruction: string;
  agent_id?: string;
  enabled: boolean;
  paused_reason?: string;
  max_per_hour: number;
  cooldown_seconds: number;
  folder_path?: string;
  connection_id?: string;
  event_types: string[];
  allow_agent_events: boolean;
  secret_hint?: string;
  event_path?: string;
  requested_by?: string;
  created_at: string;
  last_fired_at?: string;
  /** schedule only: 5-field cron, IANA zone and the next run (ISO instant). A schedule has no key and no event address. */
  cron?: string;
  timezone?: string;
  next_at?: string;
  /** Only in the answer of create and rotate: shown once. */
  secret?: string;
}
export interface TriggerRun { id: string; at: string; status: "started" | "skipped"; reason?: string; request_id?: string; event_type?: string; depth: number; origin?: string }
export interface TriggerList { office_id: string; triggers: Trigger[]; kinds: TriggerKind[] }
export interface TriggerBody {
  name: string; kind: TriggerKind; instruction: string; agent_id?: string; folder_path?: string; connection_id?: string;
  event_types?: string[]; max_per_hour?: number; cooldown_seconds?: number; allow_agent_events?: boolean; enabled?: boolean;
  cron?: string; timezone?: string;
}
export type TriggerPatch = Partial<Pick<Trigger, "name" | "instruction" | "agent_id" | "enabled" | "max_per_hour" | "cooldown_seconds" | "event_types" | "folder_path" | "allow_agent_events" | "cron" | "timezone">>;

const office = (id: string) => `/offices/${encodeURIComponent(id)}/triggers`;
const one = (id: string) => `/triggers/${encodeURIComponent(id)}`;

export const triggersApi = {
  list: async (officeId: string): Promise<TriggerList> => {
    if (MOCK) return { office_id: officeId, triggers: [], kinds: TRIGGER_KINDS };
    const r = await call<Partial<TriggerList>>("GET", office(officeId));
    return { office_id: r.office_id ?? officeId, triggers: r.triggers ?? [], kinds: r.kinds ?? TRIGGER_KINDS };
  },
  create: (officeId: string, b: TriggerBody) => call<Trigger>("POST", office(officeId), b),
  update: (id: string, b: TriggerPatch) => call<Trigger>("PATCH", one(id), b),
  remove: async (id: string): Promise<void> => { await call("DELETE", one(id)); },
  rotate: (id: string) => call<Trigger>("POST", `${one(id)}/rotate-secret`),
  runs: async (id: string): Promise<TriggerRun[]> => {
    if (MOCK) return [];
    const r = await call<{ runs?: TriggerRun[] }>("GET", `${one(id)}/runs`);
    return r.runs ?? [];
  },
};
