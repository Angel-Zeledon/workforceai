import { call } from "./api";
import type { Absence, AbsenceMember } from "./absenceLogic";

/** Substitute approver. Contract: backend/internal/api/absences.go (GET/PUT/DELETE /me/absence, admin: /absences, /absences/{user_id}). */
export const absenceApi = {
  mine: async (): Promise<Absence | null> => (await call<{ absence: Absence | null }>("GET", "/me/absence")).absence ?? null,
  set: async (body: { substitute_id: string; from: string; until: string }): Promise<Absence> => (await call<{ absence: Absence }>("PUT", "/me/absence", body)).absence,
  clear: async (): Promise<void> => { await call("DELETE", "/me/absence"); },
  /** Admin: every delegation of the organization (a bare list). */
  all: async (): Promise<Absence[]> => {
    const rows = await call<Absence[]>("GET", "/absences");
    return Array.isArray(rows) ? rows : [];
  },
  /** Admin: set the delegation of someone else. */
  setFor: async (userId: string, body: { substitute_id: string; from: string; until: string }): Promise<Absence> =>
    (await call<{ absence: Absence }>("PUT", `/absences/${encodeURIComponent(userId)}`, body)).absence,
  /** Admin: end the delegation of someone else. */
  clearFor: async (userId: string): Promise<void> => { await call("DELETE", `/absences/${encodeURIComponent(userId)}`); },
  members: async (): Promise<AbsenceMember[]> => (await call<{ members: AbsenceMember[] }>("GET", "/auth/members")).members ?? [],
};
