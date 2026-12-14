import { call } from "./api";
import { MOCK } from "./config";

/** The calendar of a department and the chat suggestions of the moment. Contract: backend/internal/api/cycles.go
 *  (internal/cycles). The server decides who sees what: the leader of the department and the direction manage the
 *  calendar; everyone else gets only suggestions. */
export interface CycleSource { label: string; url?: string }
export interface CycleCalendarInfo {
  country: string; region?: string; name: string; version?: string; reviewed?: string;
  /** baseline: checked against the sources; preliminary: not checked line by line yet. */
  status?: "baseline" | "preliminary";
  /** No data for the country: only weekends count. */
  approximate: boolean; confirm?: string; sources?: CycleSource[];
}
export type AgentState = "ok" | "assistant" | "left";
export interface CycleActive {
  trigger_id: string; enabled: boolean; paused_reason?: string; agent_id: string; agent_state: AgentState;
  hour: number; offset_bdays: number; instruction: string; next_date?: string; last_fired_at?: string; broken?: boolean;
}
export interface CycleTask {
  text: string; agent_role: string; audience: "all" | "leader"; folder?: string; hour: number; offset_bdays: number; date: string; active?: CycleActive;
}
export interface CycleItem {
  event_id: string; title: string; note?: string; date: string; weekday: number; days_until: number;
  cadence: "daily" | "weekly" | "monthly" | "bimonthly" | "quarterly" | "annual";
  legal: boolean; source?: string; reviewed?: string; confirm?: string; adjustable?: boolean; task?: CycleTask;
}
export interface CycleHoliday { date: string; name: string; origin: "national" | "region" | "year" | "company" }
export interface CycleExtra { date: string; name?: string; remove?: boolean }
export interface CycleSettings {
  office_id: string; country: string; region?: string; timezone?: string; profession?: string; extra?: CycleExtra[]; updated_at?: string;
}
export interface CycleView {
  office_id: string; today: string; country: string; region?: string; country_from?: string; timezone: string;
  profession: string; profession_from?: string; settings: CycleSettings; calendar: CycleCalendarInfo;
  items: CycleItem[]; holidays: CycleHoliday[]; orphans: string[]; needs_country: boolean;
}
export interface CycleCountry { country: string; name: string; timezone: string; status: string; reviewed: string; regions: { id: string; name: string }[] }
export interface CycleSuggestion { text: string; event_id: string; office_id: string; when: "overdue" | "today" | "soon"; date: string; legal: boolean }
export interface CycleTaskPatch { enabled?: boolean; agent_id?: string; hour?: number; offset_bdays?: number; instruction?: string }

const base = (office: string) => `/offices/${encodeURIComponent(office)}/cycles`;

export const cyclesApi = {
  view: (office: string, lang: string) => call<CycleView>("GET", `${base(office)}?lang=${encodeURIComponent(lang)}`),
  saveSettings: (office: string, s: Omit<CycleSettings, "office_id">) => call<CycleSettings>("PUT", `${base(office)}/settings`, s),
  activate: (office: string, event: string, body: { agent_id?: string; hour?: number; locale?: string } = {}) =>
    call<{ trigger_id: string }>("POST", `${base(office)}/tasks/${encodeURIComponent(event)}`, body),
  patch: (office: string, event: string, p: CycleTaskPatch) => call<{ trigger_id: string }>("PATCH", `${base(office)}/tasks/${encodeURIComponent(event)}`, p),
  remove: async (office: string, event: string): Promise<void> => { await call("DELETE", `${base(office)}/tasks/${encodeURIComponent(event)}`); },
  countries: async (lang: string): Promise<{ countries: CycleCountry[]; professions: string[] }> => {
    if (MOCK) return { countries: [], professions: [] };
    const r = await call<Partial<{ countries: CycleCountry[]; professions: string[] }>>("GET", `/cycles/countries?lang=${encodeURIComponent(lang)}`);
    return { countries: r.countries ?? [], professions: r.professions ?? [] };
  },
  /** An empty list is normal (no cycle for this person, or the call failed): the chat keeps its own suggestions. */
  suggestions: async (lang: string): Promise<CycleSuggestion[]> => {
    if (MOCK) return [];
    try { return (await call<{ suggestions?: CycleSuggestion[] }>("GET", `/me/suggestions?lang=${encodeURIComponent(lang)}`)).suggestions ?? []; }
    catch { return []; }
  },
};
