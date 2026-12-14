/** Pure rules of the access and erasure of one person (tested in personErasureLogic.test.mjs). */

export interface PersonPlan {
  person: { id: string; name: string; email: string; role: string; member: boolean; other_orgs: boolean };
  chats: number; messages: number; notes: number; deleted_rows: number; deattributed_rows: number; mention_rows: number;
  audit_entries: number; sessions: number; agents_without_responsible: number; keeps_account: boolean;
  held: boolean; held_reason?: string;
}

/** What the confirmation must match: the person's name or e-mail, ignoring case and surrounding spaces. */
export function confirmMatches(typed: string, p: { name: string; email: string }): boolean {
  const v = typed.trim().toLowerCase();
  if (v === "") return false;
  return v === p.name.trim().toLowerCase() || v === p.email.trim().toLowerCase();
}

/** The counters worth showing (never zero lines), as [i18n key, number]. */
export function planLines(p: PersonPlan): [string, number][] {
  const all: [string, number][] = [
    ["person.plan.chats", p.chats], ["person.plan.messages", p.messages], ["person.plan.notes", p.notes],
    ["person.plan.sessions", p.sessions], ["person.plan.deattributed", p.deattributed_rows],
    ["person.plan.mentions", p.mention_rows], ["person.plan.audit", p.audit_entries],
  ];
  return all.filter(([, n]) => n > 0);
}

/** Whether the erase button can be pressed: confirmed, not held, nothing running. */
export function canErase(p: PersonPlan | null, typed: string, busy: boolean): boolean {
  return !!p && !p.held && !busy && confirmMatches(typed, p.person);
}

/** The i18n key of what went wrong (the server code), never the code itself. */
export function erasureErrorKey(code: string): string {
  switch (code) {
    case "person_legal_hold": return "person.err.hold";
    case "name_mismatch": return "person.err.name";
    case "erase_self": return "person.err.self";
    case "last_owner": return "person.err.owner";
    case "not_found": return "person.err.notFound";
    case "unavailable": return "person.err.unavailable";
    case "protected": return "person.err.protected";
    default: return "person.err.failed";
  }
}
