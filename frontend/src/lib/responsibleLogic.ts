/** Pure helpers of "who answers for each agent" (backend/internal/offices/responsible.go). No React, no network. */

export interface WithResponsible {
  responsible_id?: string;
  responsible_name?: string;
  responsible_missing?: boolean;
}

/** Filter value for "no responsible"; any other non-empty value is a person id. */
export const NO_RESPONSIBLE = "__none__";

export function isUnowned(e: WithResponsible): boolean {
  return e.responsible_missing === true;
}

/** Entries kept by the responsible filter ("" keeps everything). */
export function filterByResponsible<T extends WithResponsible>(list: readonly T[], filter: string): T[] {
  if (!filter) return [...list];
  if (filter === NO_RESPONSIBLE) return list.filter(isUnowned);
  return list.filter((e) => !isUnowned(e) && e.responsible_id === filter);
}

/** The people that can be picked in the filter, by name; empty when the server does not send responsibles. */
export function responsibleChoices(list: readonly WithResponsible[]): { id: string; name: string }[] {
  const seen = new Map<string, string>();
  for (const e of list) if (!isUnowned(e) && e.responsible_id) seen.set(e.responsible_id, e.responsible_name || e.responsible_id);
  return [...seen].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name));
}

/** People who can be assigned to an agent of an office: its leaders and members, once each, by name. The server still
 *  checks (a member of the office, or the direction). */
export function assignable(office: { leads?: { user_id: string; name: string }[]; members?: { user_id: string; name: string }[] } | undefined,
  direction: readonly { user_id: string; name: string }[] = []): { user_id: string; name: string }[] {
  const seen = new Map<string, string>();
  for (const p of [...(office?.leads ?? []), ...(office?.members ?? []), ...direction]) if (!seen.has(p.user_id)) seen.set(p.user_id, p.name);
  return [...seen].map(([user_id, name]) => ({ user_id, name })).sort((a, b) => a.name.localeCompare(b.name));
}

/** The i18n key of the error shown when changing the responsible fails (never the technical text). */
export function responsibleErrorKey(err: unknown): string {
  const s = String(err);
  if (s.includes("403")) return "resp.err.forbidden";
  if (s.includes("400")) return "resp.err.invalid";
  return "resp.err.generic";
}
