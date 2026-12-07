/** "Cómo trabajamos": the instructions every agent follows (company's and each department's). Pure: tests in houseRulesLogic.test.mjs.
 *  Contract: backend/internal/api/house_rules.go. The server decides who reads and who writes; this only presents it. */

export type RulesScope = "company" | "office";

/** The longest text of one layer; the server sends its own (max_chars) and refuses what is over it. */
export const RULES_MAX = 4000;

export interface RulesView {
  scope: RulesScope; ref: string; name: string; body: string;
  /** 0 = nothing written yet. */
  version: number; author_name?: string; updated_at?: string;
  can_write: boolean; max_chars: number;
}

export interface RulesVersion {
  id: string; scope: RulesScope; ref: string; version: number; body: string;
  author_id: string; author_name: string; restored_from?: number; created_at: string;
}

/** The General office is the whole company's: its instructions are the company's. */
export function layerOf(officeId: string | undefined, general: boolean | undefined): { scope: RulesScope; ref: string } {
  return !officeId || general ? { scope: "company", ref: "" } : { scope: "office", ref: officeId };
}

/** Characters as the server counts them (code points, not UTF-16 units). */
export function charCount(text: string): number {
  let n = 0;
  for (const _ of text.replace(/\r\n?/g, "\n").trim()) n++;
  return n;
}

export type RulesIssue = "long" | "same" | null;

/** Why the text cannot be saved now ("same": nothing changed). Empty is allowed once something was written (it clears it). */
export function rulesIssue(text: string, saved: string, max = RULES_MAX): RulesIssue {
  if (charCount(text) > max) return "long";
  if (text.replace(/\r\n?/g, "\n").trim() === saved.replace(/\r\n?/g, "\n").trim()) return "same";
  return null;
}

/** Characters left to write (negative when over). */
export const rulesLeft = (text: string, max = RULES_MAX): number => max - charCount(text);

/** What a history row says: "restored" (a return to an earlier version) or "saved". */
export const versionKind = (v: Pick<RulesVersion, "restored_from">): "restored" | "saved" => (v.restored_from ? "restored" : "saved");

/** The versions an editor can go back to: every one but the current (the first in the list, newest first). */
export function restorable(versions: RulesVersion[]): RulesVersion[] {
  return versions.slice(1);
}

/** A starting point for the company's text: the things a company usually sets down (shown as placeholder, never saved). */
export const RULES_TOPICS = ["tone", "language", "signature", "private", "escalate", "glossary"] as const;
