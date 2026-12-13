import { API_URL, MOCK } from "@/lib/config";
import { authFetch } from "@/lib/session";
import type { PersonPlan } from "./personErasureLogic";

/**
 * Contract: backend/internal/api/tenantdata_person.go
 *   GET  /me/data-export                    the person's own data (ZIP)
 *   GET  /compliance/people/{id}/erasure    preview (counts, legal hold)
 *   GET  /compliance/people/{id}/export     a person's data (ZIP)
 *   POST /compliance/people/{id}/erasure    {confirm, reason}
 *   GET  /compliance/erasures               record of erasures (counts, never names)
 */
export interface ErasureResult { id: string; pseudonym: string; at: string; deleted_rows?: number; account_deleted: boolean }
export interface ErasureRecord { id: string; pseudonym: string; requested_by: string; at: string; mapping_shredded: boolean }

export class PersonDataError extends Error {
  constructor(public status: number, public code: string, public retryAfter = 0) { super(code || String(status)); }
}

async function fail(res: Response): Promise<never> {
  let code = "";
  try { code = String(((await res.json()) as { code?: string }).code ?? ""); } catch { /* not JSON */ }
  throw new PersonDataError(res.status, code, Number(res.headers.get("Retry-After") ?? 0));
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (MOCK) throw new PersonDataError(404, "unavailable");
  const res = await authFetch(`${API_URL}${path}`, {
    method, cache: "no-store",
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) return fail(res);
  return (await res.json()) as T;
}

async function save(path: string, fallback: string): Promise<void> {
  if (MOCK) throw new PersonDataError(404, "unavailable");
  const res = await authFetch(`${API_URL}${path}`, { cache: "no-store" });
  if (!res.ok) return fail(res);
  const blob = await res.blob();
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? fallback;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export const personDataApi = {
  downloadMine: () => save("/me/data-export", "mis-datos.zip"),
  preview: (id: string) => json<PersonPlan>("GET", `/compliance/people/${encodeURIComponent(id)}/erasure`),
  downloadPerson: (id: string) => save(`/compliance/people/${encodeURIComponent(id)}/export`, "datos-persona.zip"),
  erase: (id: string, confirm: string, reason: string) => json<ErasureResult>("POST", `/compliance/people/${encodeURIComponent(id)}/erasure`, { confirm, reason }),
  erasures: async () => (await json<{ erasures: ErasureRecord[] }>("GET", "/compliance/erasures")).erasures,
};
