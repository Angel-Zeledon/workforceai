// Who can read the chats an employee has with the agents: pure helpers of the notice the employee sees and of the rule the
// compliance function records per country. The server decides everything; this only presents it.

export interface ChatRead { id: string; via: string; basis: string; at: string }

export interface ChatNotice {
  readable: boolean;
  readers: string[];
  country: string;
  legal_basis?: string;
  reads_shown: boolean;
  leader_reads: boolean;
  reads: ChatRead[];
}

export interface ChatRule { country: string; mode: "none" | "legal_basis"; legal_basis: string; notify_employee: boolean; updated_by?: string; updated_at?: string }

export const MIN_BASIS = 10;
export const MAX_BASIS = 600;
export const DEFAULT_COUNTRY = "*";

/** The two sentences every employee reads: what can be read and by whom (i18n keys, never text from the server). */
export function noticeKeys(n: Pick<ChatNotice, "readable" | "readers" | "reads_shown">): string[] {
  if (!n.readable) return ["chatpriv.none", "chatpriv.leader"];
  const keys = ["chatpriv.readable", "chatpriv.leader"];
  keys.push(n.reads_shown ? "chatpriv.reads.shown" : "chatpriv.reads.hidden");
  return keys;
}

/** The label key of what read the chats (the search, the export, an exceptional access). */
export function viaKey(via: string): string {
  if (via === "compliance.export") return "chatpriv.via.export";
  if (via.startsWith("exceptional_access")) return "chatpriv.via.access";
  return "chatpriv.via.search";
}

/** A country as the rule keys it: two letters in capitals, or * for everybody else. "" when it is none of them. */
export function normCountry(v: string): string {
  const c = v.replace(/\s+/g, "").toUpperCase();
  return c === DEFAULT_COUNTRY || /^[A-Z]{2}$/.test(c) ? c : "";
}

/** The rule can be saved: a valid country and, when it allows reading, a legal basis of a real length. */
export function canSaveRule(country: string, mode: string, basis: string): boolean {
  if (normCountry(country) === "") return false;
  if (mode === "none") return true;
  const n = basis.trim().length;
  return mode === "legal_basis" && n >= MIN_BASIS && n <= MAX_BASIS;
}

/** The rules in the order of the screen: the default first, then the countries. */
export function sortRules(rs: ChatRule[]): ChatRule[] {
  return [...rs].sort((a, b) => (a.country === DEFAULT_COUNTRY ? -1 : b.country === DEFAULT_COUNTRY ? 1 : a.country.localeCompare(b.country)));
}

/** A department that shows no figures because it is smaller than the smallest group the company shows. */
export function isSuppressed(d: { suppressed?: boolean }): boolean { return d.suppressed === true; }

/** The smallest group a company may ask for (the server clamps it too). */
export const MIN_GROUP = 5;
export const MAX_GROUP = 50;

/** The smallest group the person typed, or null when it is not a whole number between 5 and 50. */
export function parseMinGroup(v: string): number | null {
  const n = Number(v.trim());
  return Number.isInteger(n) && n >= MIN_GROUP && n <= MAX_GROUP ? n : null;
}
