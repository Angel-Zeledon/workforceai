import type { Trigger, TriggerBody, TriggerKind, TriggerPatch } from "./triggersApi";

/** Why an event did not start work: the `reason` of a run (backend/internal/triggers/types.go, Skip*). Each one has the
 *  sentence `trg.reason.<reason>` in every language; the test reads the backend file and checks all of them. */
export const RUN_REASONS = [
  "disabled", "paused", "org_blocked", "event_type", "folder_out_of_office", "agent_origin", "loop", "too_deep", "duplicate_event",
  "duplicate_payload", "cooldown", "rate_limited", "org_rate_limited", "agent_other_office", "office_unavailable", "budget_exceeded",
  "budget_unavailable", "request_refused", "no_requester", "requester_left", "activity_unavailable",
] as const;

/** i18n key of the sentence for a run's reason ("" when it started). An unknown reason gets the generic sentence. */
export function runReasonKey(reason: string | undefined | null): string {
  if (!reason) return "";
  return (RUN_REASONS as readonly string[]).includes(reason) ? `trg.reason.${reason}` : "trg.reason.unknown";
}

export const kindKey = (k: string): string => (k === "webhook" || k === "connector_event" || k === "folder" || k === "schedule" ? `trg.kind.${k}` : "trg.kind.unknown");

export type TriggerState = "paused" | "off" | "on";
export const triggerState = (t: Pick<Trigger, "enabled" | "paused_reason">): TriggerState => (t.paused_reason ? "paused" : t.enabled ? "on" : "off");
/** Only the signed kinds have a key (a schedule has none, and no event address either). */
export const hasSecret = (k: TriggerKind): boolean => k === "webhook" || k === "connector_event";

// ---------------------------------------------------------------------------------------------------------------------
// Schedules: a friendly builder over a 5-field cron ("min hour day-of-month month day-of-week"), the zone and validation.
// The server validates again and answers with a generic bad request; this only saves a round trip.

export const TRIGGER_ZONES = [
  "America/Mexico_City", "America/Bogota", "America/Lima", "America/Santiago", "America/Argentina/Buenos_Aires", "America/Sao_Paulo",
  "America/New_York", "America/Chicago", "America/Los_Angeles", "Europe/Madrid", "UTC",
] as const;

/** The browser's zone when it is one of the offered ones; otherwise UTC. */
export function defaultZone(browserZone?: string): string {
  let z = browserZone;
  if (z === undefined) { try { z = Intl.DateTimeFormat().resolvedOptions().timeZone; } catch { z = ""; } }
  return (TRIGGER_ZONES as readonly string[]).includes(z ?? "") ? (z as string) : "UTC";
}

/** A zone the browser knows (an edited trigger may carry one that is not in the short list: it still counts). */
export function isKnownZone(z: string): boolean {
  if ((TRIGGER_ZONES as readonly string[]).includes(z)) return true;
  try { new Intl.DateTimeFormat("en", { timeZone: z }); return true; } catch { return false; }
}

/** The zones to offer: the short list plus the one the trigger already has, if it is another. */
export const zoneOptions = (current: string): string[] => (current && !(TRIGGER_ZONES as readonly string[]).includes(current) ? [...TRIGGER_ZONES, current] : [...TRIGGER_ZONES]);

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
export const MIN_GAP_MINUTES = 5;

interface FieldSpec { min: number; max: number; names?: string[]; first?: number }
const FIELDS: FieldSpec[] = [
  { min: 0, max: 59 }, { min: 0, max: 23 }, { min: 1, max: 31 }, { min: 1, max: 12, names: MONTHS, first: 1 }, { min: 0, max: 7, names: DAYS, first: 0 },
];

function fieldValue(raw: string, f: FieldSpec): number | null {
  const low = raw.toLowerCase();
  if (f.names) { const i = f.names.indexOf(low); if (i >= 0) return i + (f.first ?? 0); }
  if (!/^\d{1,2}$/.test(low)) return null;
  const n = Number(low);
  return n >= f.min && n <= f.max ? n : null;
}

/** The values a field matches (null when it is malformed). Day-of-week 7 counts as Sunday (0). */
export function fieldValues(text: string, idx: number): number[] | null {
  const f = FIELDS[idx];
  const out = new Set<number>();
  if (!text) return null;
  const top = idx === 4 ? 6 : f.max;
  for (const part of text.split(",")) {
    const [range, stepRaw, extra] = part.split("/");
    if (extra !== undefined || !range) return null;
    let step = 1;
    if (stepRaw !== undefined) {
      if (!/^\d{1,2}$/.test(stepRaw)) return null;
      step = Number(stepRaw);
      if (step < 1) return null;
    }
    let from: number, to: number;
    if (range === "*") { from = f.min; to = top; }
    else if (range.includes("-")) {
      const [a, b, more] = range.split("-");
      if (more !== undefined) return null;
      const va = fieldValue(a, f), vb = fieldValue(b, f);
      if (va === null || vb === null || va > vb) return null;
      from = va; to = vb;
    } else {
      const v = fieldValue(range, f);
      if (v === null) return null;
      from = v; to = stepRaw !== undefined ? top : v;
    }
    for (let n = from; n <= to; n += step) out.add(idx === 4 && n === 7 ? 0 : n);
  }
  return [...out].sort((a, b) => a - b);
}

export type CronIssue = "fields" | "minute" | "hour" | "day" | "month" | "weekday" | "gap";
/** The first thing wrong with a cron text, or null. The minute field may not hold two values closer than 5 minutes. */
export function cronIssue(cron: string): CronIssue | null {
  const parts = cron.trim().split(/\s+/);
  if (parts.length !== 5 || parts[0] === "") return "fields";
  const keys: CronIssue[] = ["minute", "hour", "day", "month", "weekday"];
  const vals = parts.map((p, i) => fieldValues(p, i));
  for (let i = 0; i < 5; i++) if (!vals[i] || vals[i]!.length === 0) return keys[i];
  const m = vals[0]!;
  for (let i = 1; i < m.length; i++) if (m[i] - m[i - 1] < MIN_GAP_MINUTES) return "gap";
  return null;
}

export type ScheduleMode = "weekdays" | "daily" | "weekly" | "monthly" | "every" | "advanced";
export interface ScheduleDraft {
  mode: ScheduleMode;
  /** "HH:MM" */
  time: string;
  /** 0 = Sunday .. 6 */
  weekday: number;
  /** 1..31 */
  day: number;
  every: number;
  unit: "minutes" | "hours";
  /** The free cron of the "Avanzado" mode. */
  advanced: string;
}
export const DEFAULT_SCHEDULE: ScheduleDraft = { mode: "weekdays", time: "09:00", weekday: 1, day: 1, every: 30, unit: "minutes", advanced: "0 9 * * mon-fri" };
export const SCHEDULE_MODES: ScheduleMode[] = ["weekdays", "daily", "weekly", "monthly", "every", "advanced"];

const parseTime = (time: string): [number, number] | null => {
  const m = /^(\d{1,2}):(\d{2})$/.exec(time);
  if (!m) return null;
  const h = Number(m[1]), mi = Number(m[2]);
  return h <= 23 && mi <= 59 ? [h, mi] : null;
};

/** The cron the builder stands for ("" when the time is not valid yet). */
export function buildCron(s: ScheduleDraft): string {
  if (s.mode === "advanced") return s.advanced.trim().replace(/\s+/g, " ");
  if (s.mode === "every") {
    const n = Math.trunc(s.every);
    return s.unit === "minutes" ? `*/${n} * * * *` : `0 */${n} * * *`;
  }
  const t = parseTime(s.time);
  if (!t) return "";
  const [h, m] = t;
  if (s.mode === "weekdays") return `${m} ${h} * * mon-fri`;
  if (s.mode === "daily") return `${m} ${h} * * *`;
  if (s.mode === "weekly") return `${m} ${h} * * ${DAYS[((Math.trunc(s.weekday) % 7) + 7) % 7]}`;
  return `${m} ${h} ${Math.trunc(s.day)} * *`;
}
/** The cron of a whole draft (the builder, or the free field). */
export const draftCron = (d: { sched: ScheduleDraft }): string => buildCron(d.sched);

const pad = (n: number) => String(n).padStart(2, "0");
/** The builder state of an existing cron; one that no preset explains goes to the free field. */
export function scheduleOfCron(cron: string): ScheduleDraft {
  const c = cron.trim().replace(/\s+/g, " ");
  if (!c) return { ...DEFAULT_SCHEDULE };
  const adv: ScheduleDraft = { ...DEFAULT_SCHEDULE, mode: "advanced", advanced: c };
  let m = /^\*\/(\d{1,2}) \* \* \* \*$/.exec(c);
  if (m && Number(m[1]) >= MIN_GAP_MINUTES) return { ...DEFAULT_SCHEDULE, mode: "every", unit: "minutes", every: Number(m[1]), advanced: c };
  m = /^0 \*\/(\d{1,2}) \* \* \*$/.exec(c);
  if (m && Number(m[1]) >= 1 && Number(m[1]) <= 23) return { ...DEFAULT_SCHEDULE, mode: "every", unit: "hours", every: Number(m[1]), advanced: c };
  m = /^(\d{1,2}) (\d{1,2}) (\*|\d{1,2}) \* (\*|[a-z0-9-]+)$/i.exec(c);
  if (!m) return adv;
  const time = `${pad(Number(m[2]))}:${pad(Number(m[1]))}`;
  if (!parseTime(time)) return adv;
  const dom = m[3], dow = m[4];
  const base = { ...DEFAULT_SCHEDULE, time, advanced: c };
  if (dom === "*" && /^(mon-fri|1-5)$/i.test(dow)) return { ...base, mode: "weekdays" };
  if (dom === "*" && dow === "*") return { ...base, mode: "daily" };
  if (dom === "*") {
    const v = fieldValues(dow, 4);
    return v && v.length === 1 && /^([a-z]{3}|\d)$/i.test(dow) ? { ...base, mode: "weekly", weekday: v[0] } : adv;
  }
  return dow === "*" && Number(dom) >= 1 && Number(dom) <= 31 ? { ...base, mode: "monthly", day: Number(dom) } : adv;
}

/** The same instant written in the trigger's own zone ("12 dic 2026, 9:00 · America/Mexico_City"). */
export function fmtInZone(iso: string | undefined, zone: string | undefined, locale: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const fmt = (tz?: string) => new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short", ...(tz ? { timeZone: tz } : {}) }).format(d);
  try { return zone ? `${fmt(zone)} · ${zone}` : fmt(); } catch { return fmt(); }
}

/** i18n key and variables of the plain-language summary of a schedule (`trg.sched.sum.<mode>`; `dow` is 0..6 for `trg.sched.dow.<n>`). */
export function scheduleSummary(s: ScheduleDraft): { key: string; vars: Record<string, string | number> } {
  const time = parseTime(s.time) ? s.time : "";
  switch (s.mode) {
    case "weekdays": return { key: "trg.sched.sum.weekdays", vars: { time } };
    case "daily": return { key: "trg.sched.sum.daily", vars: { time } };
    case "weekly": return { key: "trg.sched.sum.weekly", vars: { time, dow: s.weekday } };
    case "monthly": return { key: "trg.sched.sum.monthly", vars: { time, day: Math.trunc(s.day) } };
    case "every": return { key: s.unit === "hours" ? "trg.sched.sum.hours" : "trg.sched.sum.minutes", vars: { n: Math.trunc(s.every) } };
    default: return { key: "trg.sched.sum.advanced", vars: { cron: buildCron(s) } };
  }
}

// ---------------------------------------------------------------------------------------------------------------------
// Who does the work: limited to the agents of the department.

export interface AgentChoice { id: string; name: string }
/** The agents the viewer sees in one office (`agents` of GET /offices), by name; `names` comes from GET /agents. */
export function officeAgentChoices(offices: { id: string; agents?: string[] }[], officeId: string, names: Record<string, string | undefined>, unnamed: string): AgentChoice[] {
  const ids = offices.find((o) => o.id === officeId)?.agents ?? [];
  return [...new Set(ids)].map((id) => ({ id, name: names[id]?.trim() || unnamed })).sort((a, b) => a.name.localeCompare(b.name));
}
/** The trigger points at an agent that is no longer in the department: it is skipped until changed. */
export const agentOutsideOffice = (agentId: string, choices: AgentChoice[]): boolean => !!agentId && !choices.some((c) => c.id === agentId);

// ---------------------------------------------------------------------------------------------------------------------

export interface TriggerDraft {
  name: string; kind: TriggerKind; instruction: string; folder_path: string; connection_id: string; event_types: string[];
  max_per_hour: number; cooldown_seconds: number; allow_agent_events: boolean;
  /** "" = the department's assistant decides who does the work. */
  agent_id: string;
  /** schedule only: the builder (or the free cron) and the zone. */
  sched: ScheduleDraft; timezone: string;
}
export const TRIGGER_LIMITS = { name: 80, instruction: 2000, maxPerHour: [1, 60], cooldown: [0, 3600] } as const;
export const emptyTriggerDraft = (zone: string = defaultZone()): TriggerDraft => ({
  name: "", kind: "webhook", instruction: "", folder_path: "", connection_id: "", event_types: [], max_per_hour: 10, cooldown_seconds: 60,
  allow_agent_events: false, agent_id: "", sched: { ...DEFAULT_SCHEDULE }, timezone: zone,
});

export type TriggerIssue = "name_required" | "name_long" | "instruction_required" | "instruction_long" | "folder_required" | "connection_required" | "events_required" | "rate_range" | "cooldown_range" | "cron_invalid" | "cron_gap" | "zone_invalid";
/** The first thing wrong with a draft (`trg.err.<issue>`), or null. */
export function triggerIssue(d: TriggerDraft): TriggerIssue | null {
  const name = d.name.trim();
  if (!name) return "name_required";
  if ([...name].length > TRIGGER_LIMITS.name) return "name_long";
  const ins = d.instruction.trim();
  if (!ins) return "instruction_required";
  if ([...ins].length > TRIGGER_LIMITS.instruction) return "instruction_long";
  if (d.kind === "folder" && !d.folder_path.trim()) return "folder_required";
  if (d.kind === "connector_event") {
    if (!d.connection_id) return "connection_required";
    if (d.event_types.length === 0) return "events_required";
  }
  if (d.kind === "schedule") {
    const c = cronIssue(draftCron(d));
    if (c) return c === "gap" ? "cron_gap" : "cron_invalid";
    if (!d.timezone || !isKnownZone(d.timezone)) return "zone_invalid";
  }
  if (!Number.isInteger(d.max_per_hour) || d.max_per_hour < TRIGGER_LIMITS.maxPerHour[0] || d.max_per_hour > TRIGGER_LIMITS.maxPerHour[1]) return "rate_range";
  if (!Number.isInteger(d.cooldown_seconds) || d.cooldown_seconds < TRIGGER_LIMITS.cooldown[0] || d.cooldown_seconds > TRIGGER_LIMITS.cooldown[1]) return "cooldown_range";
  return null;
}

/** The body sent to create: only what the kind uses. */
export function triggerBody(d: TriggerDraft): TriggerBody {
  const b: TriggerBody = { name: d.name.trim(), kind: d.kind, instruction: d.instruction.trim(), max_per_hour: d.max_per_hour, cooldown_seconds: d.cooldown_seconds, enabled: true };
  if (d.kind === "folder") { b.folder_path = d.folder_path.trim(); b.allow_agent_events = d.allow_agent_events; }
  if (d.kind === "connector_event") { b.connection_id = d.connection_id; b.event_types = d.event_types; }
  if (d.kind === "schedule") { b.cron = draftCron(d); b.timezone = d.timezone; }
  b.agent_id = d.agent_id;
  return b;
}

export const draftOf = (t: Trigger): TriggerDraft => ({
  name: t.name, kind: t.kind, instruction: t.instruction, folder_path: t.folder_path ?? "", connection_id: t.connection_id ?? "",
  event_types: t.event_types ?? [], max_per_hour: t.max_per_hour, cooldown_seconds: t.cooldown_seconds, allow_agent_events: t.allow_agent_events,
  agent_id: t.agent_id ?? "", sched: scheduleOfCron(t.cron ?? ""), timezone: t.timezone ?? defaultZone(),
});

/** The edit as a patch: only what changed (the kind and the connection never change). */
export function triggerPatch(before: Trigger, d: TriggerDraft): TriggerPatch {
  const p: TriggerPatch = {};
  if (d.name.trim() !== before.name) p.name = d.name.trim();
  if (d.instruction.trim() !== before.instruction) p.instruction = d.instruction.trim();
  if (d.max_per_hour !== before.max_per_hour) p.max_per_hour = d.max_per_hour;
  if (d.cooldown_seconds !== before.cooldown_seconds) p.cooldown_seconds = d.cooldown_seconds;
  if (d.agent_id !== (before.agent_id ?? "")) p.agent_id = d.agent_id;
  if (before.kind === "schedule") {
    if (draftCron(d) !== (before.cron ?? "")) p.cron = draftCron(d);
    if (d.timezone !== (before.timezone ?? "")) p.timezone = d.timezone;
  } else if (before.kind === "folder") {
    if (d.folder_path.trim() !== (before.folder_path ?? "")) p.folder_path = d.folder_path.trim();
    if (d.allow_agent_events !== before.allow_agent_events) p.allow_agent_events = d.allow_agent_events;
  } else if (before.kind === "connector_event" && JSON.stringify(d.event_types) !== JSON.stringify(before.event_types ?? [])) p.event_types = d.event_types;
  return p;
}

export const toggleIn = (list: string[], id: string): string[] => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
