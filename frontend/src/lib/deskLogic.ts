/**
 * Department help desk, «Ventanilla» (docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md, change 1). Pure rules
 * of the screens: no React, no network. Contract: backend/internal/api/desk.go. The server decides who may ask, answer
 * and configure; this only presents it.
 */

export type DeskStatus = "answered_agent" | "escalated" | "answered_person";
export type DeskReason = "not_in_docs" | "no_docs" | "sensitive" | "unavailable";

export const MAX_QUESTION = 800;
export const MAX_ANSWER = 4000;

/** A department with an open desk: a door, nothing of what is inside. */
export interface DeskDoor { office_id: string; name: string; general?: boolean }

/** A question as the person who asked it sees it: the answer and the NAMES of the cited documents. */
export interface DeskAsked {
  id: string;
  office_id: string;
  office_name: string;
  text: string;
  status: DeskStatus;
  reason?: DeskReason;
  answer?: string;
  cites: string[];
  /** The name of the person of the department who answered, when a person did. */
  answered_by?: string;
  created_at: string;
  answered_at?: string;
}

/** A question as the department sees it (with who asked). */
export interface DeskQuestion {
  id: string;
  office_id: string;
  asker_id?: string;
  asker_name?: string;
  text: string;
  status: DeskStatus;
  reason?: DeskReason;
  answer?: string;
  cites: string[];
  agent_id?: string;
  agent_name?: string;
  answered_by_name?: string;
  wrong?: boolean;
  wrong_note?: string;
  case_id?: string;
  created_at: string;
  answered_at?: string;
}

export interface DeskSettings {
  office_id: string;
  office_name: string;
  enabled: boolean;
  agent_id: string;
  /** What the department publishes besides its default folder (files or folders inside its office folder). */
  paths: string[];
  /** The default folder of published documents ("" until the desk is first turned on). */
  folder: string;
  can_manage: boolean;
  can_answer: boolean;
  waiting: number;
}

export const statusKey = (s: string): string => `desk.status.${s === "escalated" || s === "answered_person" ? s : "answered_agent"}`;

const REASONS = new Set<string>(["not_in_docs", "no_docs", "sensitive", "unavailable"]);
/** Why a question was passed to a person, in the asker's words (an unknown reason reads like the usual one). */
export const reasonKey = (r?: string): string => `desk.reason.${r && REASONS.has(r) ? r : "not_in_docs"}`;

/** Newest first. */
export const newestFirst = <T extends { created_at: string }>(list: T[]): T[] => [...list].sort((a, b) => b.created_at.localeCompare(a.created_at));

/** How many of my questions wait for a person (the small badge of the entry). */
export const waitingCount = (mine: Pick<DeskAsked, "status">[]): number => mine.filter((q) => q.status === "escalated").length;

/** Answers of a person I have not looked at yet: the ids are kept per browser. */
export function unseenAnswers(mine: Pick<DeskAsked, "id" | "status">[], seen: ReadonlySet<string>): string[] {
  return mine.filter((q) => q.status === "answered_person" && !seen.has(q.id)).map((q) => q.id);
}

export type DeskFilter = "all" | DeskStatus;
export const DESK_FILTERS: DeskFilter[] = ["escalated", "answered_agent", "answered_person", "all"];

export function filterQuestions<T extends { status: string }>(list: T[], f: DeskFilter): T[] {
  return f === "all" ? list : list.filter((q) => q.status === f);
}

/** The question may be sent: a department picked and some text within the limit. */
export function canAsk(officeId: string, text: string): boolean {
  const n = [...text.trim()].length;
  return !!officeId && n > 0 && n <= MAX_QUESTION;
}

/** The answer of a person may be sent. */
export function canAnswer(text: string): boolean {
  const n = [...text.trim()].length;
  return n > 0 && n <= MAX_ANSWER;
}

/** Adds or removes one published path (a file or a folder), keeping the order and no duplicates. */
export function togglePath(paths: string[], path: string, on: boolean): string[] {
  const rest = paths.filter((p) => p !== path);
  return on ? [...rest, path] : rest;
}

/** The part of a path shown to people: the name of the file or folder. */
export const baseName = (path: string): string => path.split("/").filter(Boolean).pop() ?? path;

/** The agents of the department that may answer (personal agents never do): the server checks it again. */
export function answeringAgents<A extends { id: string; name: string; office_id?: string }>(agents: A[], officeId: string): A[] {
  return agents.filter((a) => a.office_id === officeId).sort((x, y) => x.name.localeCompare(y.name));
}
