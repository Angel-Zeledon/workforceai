// Logic of «Directorio» (department and manager from the identity provider). Pure functions: the server decides who may
// configure it; the screen only presents what it is given. Run the tests with: node --test src/lib/directoryLogic.test.mjs

export interface DirSettings { department_claim: string; manager_claim: string; updated_at?: string }
export interface DirMapping { key: string; label: string; office_id: string; ignored: boolean; updated_at?: string }
export interface DirQueueItem { key: string; label: string; people: string[] }
export interface DirPerson { user_id: string; department: string; office_id: string; review: boolean; manager_id: string; source: string }
export interface DirView { settings: DirSettings; mappings: DirMapping[]; queue: DirQueueItem[]; people: DirPerson[] }

/** The same rule as the server: up to 80 letters, digits and _ - . : / (empty = the claim is not used). */
export function claimError(c: string): boolean {
  const v = c.trim();
  if (v === "") return false;
  return v.length > 80 || !/^[\p{L}\p{N}_\-.:/]+$/u.test(v);
}

/** What the screen sends: both names trimmed. */
export function cleanSettings(s: DirSettings): DirSettings {
  return { department_claim: s.department_claim.trim(), manager_claim: s.manager_claim.trim() };
}

/** Waiting people across the whole queue (a person is counted once, in the first department that holds them). */
export function waitingPeople(queue: DirQueueItem[]): number {
  return new Set(queue.flatMap((q) => q.people)).size;
}

/** The queue, most people first, then by name (the server sends it so; this keeps the order stable on a refresh). */
export function sortQueue(queue: DirQueueItem[]): DirQueueItem[] {
  return [...queue].sort((a, b) => b.people.length - a.people.length || a.label.localeCompare(b.label));
}

/** A choice in the office select: a value is an office id, "" nothing chosen, IGNORE the department stays out. */
export const IGNORE = "__ignore__";

/** The offices a department can be mapped to: any but the General one (it is the whole company, never a department). */
export function mappableOffices<T extends { id: string; general?: boolean }>(offices: T[]): T[] {
  return offices.filter((o) => !o.general && o.id !== "general");
}

/** Whether the choice can be saved. */
export function canMap(choice: string): boolean {
  return choice !== "";
}

/** The body of the mapping call for a choice. */
export function mappingBody(label: string, choice: string): { label: string; office_id: string; ignored: boolean } {
  return choice === IGNORE ? { label: label.trim(), office_id: "", ignored: true } : { label: label.trim(), office_id: choice, ignored: false };
}

/** The key of the sentence for an error code the server answers (anything else: undefined, the generic note shows). */
export function directoryErrorKey(code: string | undefined): string | undefined {
  return code === "invalid" ? "dirmap.err.invalid" : undefined;
}
