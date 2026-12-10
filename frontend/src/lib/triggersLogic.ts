import type { Trigger, TriggerBody, TriggerKind, TriggerPatch } from "./triggersApi";

/** Why an event did not start work: the `reason` of a run (backend/internal/triggers/types.go, Skip*). Each one has the
 *  sentence `trg.reason.<reason>` in every language; the test reads the backend file and checks all of them. */
export const RUN_REASONS = [
  "disabled", "paused", "org_blocked", "event_type", "folder_out_of_office", "agent_origin", "loop", "too_deep", "duplicate_event",
  "duplicate_payload", "cooldown", "rate_limited", "org_rate_limited", "agent_other_office", "office_unavailable", "budget_exceeded",
  "budget_unavailable", "request_refused", "no_requester", "activity_unavailable",
] as const;

/** i18n key of the sentence for a run's reason ("" when it started). An unknown reason gets the generic sentence. */
export function runReasonKey(reason: string | undefined | null): string {
  if (!reason) return "";
  return (RUN_REASONS as readonly string[]).includes(reason) ? `trg.reason.${reason}` : "trg.reason.unknown";
}

export const kindKey = (k: string): string => (k === "webhook" || k === "connector_event" || k === "folder" ? `trg.kind.${k}` : "trg.kind.unknown");

export type TriggerState = "paused" | "off" | "on";
export const triggerState = (t: Pick<Trigger, "enabled" | "paused_reason">): TriggerState => (t.paused_reason ? "paused" : t.enabled ? "on" : "off");
/** Only the signed kinds have a key. */
export const hasSecret = (k: TriggerKind): boolean => k === "webhook" || k === "connector_event";

export interface TriggerDraft {
  name: string; kind: TriggerKind; instruction: string; folder_path: string; connection_id: string; event_types: string[];
  max_per_hour: number; cooldown_seconds: number; allow_agent_events: boolean;
}
export const TRIGGER_LIMITS = { name: 80, instruction: 2000, maxPerHour: [1, 60], cooldown: [0, 3600] } as const;
export const emptyTriggerDraft = (): TriggerDraft => ({ name: "", kind: "webhook", instruction: "", folder_path: "", connection_id: "", event_types: [], max_per_hour: 10, cooldown_seconds: 60, allow_agent_events: false });

export type TriggerIssue = "name_required" | "name_long" | "instruction_required" | "instruction_long" | "folder_required" | "connection_required" | "events_required" | "rate_range" | "cooldown_range";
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
  if (!Number.isInteger(d.max_per_hour) || d.max_per_hour < TRIGGER_LIMITS.maxPerHour[0] || d.max_per_hour > TRIGGER_LIMITS.maxPerHour[1]) return "rate_range";
  if (!Number.isInteger(d.cooldown_seconds) || d.cooldown_seconds < TRIGGER_LIMITS.cooldown[0] || d.cooldown_seconds > TRIGGER_LIMITS.cooldown[1]) return "cooldown_range";
  return null;
}

/** The body sent to create: only what the kind uses. */
export function triggerBody(d: TriggerDraft): TriggerBody {
  const b: TriggerBody = { name: d.name.trim(), kind: d.kind, instruction: d.instruction.trim(), max_per_hour: d.max_per_hour, cooldown_seconds: d.cooldown_seconds, enabled: true };
  if (d.kind === "folder") { b.folder_path = d.folder_path.trim(); b.allow_agent_events = d.allow_agent_events; }
  if (d.kind === "connector_event") { b.connection_id = d.connection_id; b.event_types = d.event_types; }
  return b;
}

export const draftOf = (t: Trigger): TriggerDraft => ({
  name: t.name, kind: t.kind, instruction: t.instruction, folder_path: t.folder_path ?? "", connection_id: t.connection_id ?? "",
  event_types: t.event_types ?? [], max_per_hour: t.max_per_hour, cooldown_seconds: t.cooldown_seconds, allow_agent_events: t.allow_agent_events,
});

/** The edit as a patch: only what changed (the kind and the connection never change). */
export function triggerPatch(before: Trigger, d: TriggerDraft): TriggerPatch {
  const p: TriggerPatch = {};
  if (d.name.trim() !== before.name) p.name = d.name.trim();
  if (d.instruction.trim() !== before.instruction) p.instruction = d.instruction.trim();
  if (d.max_per_hour !== before.max_per_hour) p.max_per_hour = d.max_per_hour;
  if (d.cooldown_seconds !== before.cooldown_seconds) p.cooldown_seconds = d.cooldown_seconds;
  if (before.kind === "folder") {
    if (d.folder_path.trim() !== (before.folder_path ?? "")) p.folder_path = d.folder_path.trim();
    if (d.allow_agent_events !== before.allow_agent_events) p.allow_agent_events = d.allow_agent_events;
  } else if (before.kind === "connector_event" && JSON.stringify(d.event_types) !== JSON.stringify(before.event_types ?? [])) p.event_types = d.event_types;
  return p;
}

export const toggleIn = (list: string[], id: string): string[] => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
