/** Pure logic of the thumb of usefulness (tests: feedbackLogic.test.mjs). Contract: backend/internal/api/feedback.go. */

export type VoteValue = "up" | "down";
export type VoteReason = "incorrect" | "incomplete" | "instructions" | "other";
export const REASONS: VoteReason[] = ["incorrect", "incomplete", "instructions", "other"];
export const MAX_COMMENT = 300;

export interface MyVote { message_id: string; value: VoteValue; reason?: VoteReason | ""; comment?: string }

export interface Utility {
  votes: number;
  up: number;
  down: number;
  /** null without votes: there is nothing to say yet. */
  useful_pct: number | null;
  reasons: { reason: VoteReason; count: number }[];
}

export interface FeedbackItem { id: string; reason: VoteReason | ""; comment: string; created_at: string; case_id?: string; convertible: boolean }
export interface AgentFeedback { agent_id: string; window_days: number; utility: Utility; can_see_comments: boolean; items: FeedbackItem[] }

/** What a click on a thumb does: the same thumb again takes the vote back; the other one changes it. */
export function clickAction(current: VoteValue | undefined, clicked: VoteValue): "set" | "remove" {
  return current === clicked ? "remove" : "set";
}

/** Text typed with a down vote: one line, within the limit. */
export function cleanComment(s: string): string {
  return Array.from(s.replace(/\s+/g, " ").trim()).slice(0, MAX_COMMENT).join("");
}

export const reasonKey = (r: string): string => (REASONS.includes(r as VoteReason) ? `fb.reason.${r}` : "fb.reason.other");

/** "87 %" or "" when nobody voted. */
export const pctText = (u: Utility | null | undefined): string => (u && u.useful_pct != null ? `${u.useful_pct} %` : "");

export function pctTone(pct: number | null | undefined): "good" | "mixed" | "bad" | "none" {
  if (pct == null) return "none";
  return pct >= 80 ? "good" : pct >= 60 ? "mixed" : "bad";
}

/** The message of an error: never a status code. */
export function errKey(e: unknown): string {
  const status = (e as { status?: number })?.status;
  if (status === 403) return "fb.error.forbidden";
  if (status === 404) return "fb.error.gone";
  if (status === 409) return "fb.error.converted";
  const code = (e as { code?: string })?.code ?? "";
  if (code === "too_many_cases") return "empTest.error.many";
  return "fb.error.action";
}

/** Only the answers of an agent in the chats a person reads can be rated (not team traffic, not their own messages). */
export function canRate(m: { id: string; from: string; kind: string; conversation: string; card?: unknown; helper_group_id?: unknown }): boolean {
  if (m.id.startsWith("local:") || m.from === "user" || m.from === "system" || m.card || m.helper_group_id) return false;
  if (m.kind !== "chat" && m.kind !== "answer") return false;
  return m.conversation === "office" || m.conversation.startsWith("agent:");
}
