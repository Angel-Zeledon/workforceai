import { call } from "./api";
import type { Absence, AbsenceMember } from "./absenceLogic";

/** Substitute approver. Contract: backend/internal/api/absences.go (GET/PUT/DELETE /me/absence, admin: /absences/{user_id}). */
export const absenceApi = {
  mine: async (): Promise<Absence | null> => (await call<{ absence: Absence | null }>("GET", "/me/absence")).absence ?? null,
  set: async (body: { substitute_id: string; from: string; until: string }): Promise<Absence> => (await call<{ absence: Absence }>("PUT", "/me/absence", body)).absence,
  clear: async (): Promise<void> => { await call("DELETE", "/me/absence"); },
  members: async (): Promise<AbsenceMember[]> => (await call<{ members: AbsenceMember[] }>("GET", "/auth/members")).members ?? [],
};
