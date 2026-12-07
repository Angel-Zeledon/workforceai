import { call } from "./api";
import { normalizeItem, type LibInput, type LibItem } from "./requestLibraryLogic";

/** Contract: backend/internal/api/request_library.go (/api/v1/request-library). In the demo, lib/mock/request-library-mock.ts answers. */
const base = "/request-library";
const rows = (x: unknown): LibItem[] => (Array.isArray(x) ? x.map(normalizeItem) : []);

export const requestLibraryApi = {
  /** What the person may use: their departments, the company and their own. */
  list: async (q = ""): Promise<LibItem[]> => rows(await call<unknown>("GET", `${base}${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`)),
  /** For leads and direction: everything of the departments they manage (proposals and archived included). */
  manage: async (): Promise<LibItem[]> => rows(await call<unknown>("GET", `${base}?manage=1`)),
  create: async (b: LibInput): Promise<LibItem> => normalizeItem(await call<unknown>("POST", base, b)),
  update: async (id: string, b: LibInput): Promise<LibItem> => normalizeItem(await call<unknown>("PUT", `${base}/${encodeURIComponent(id)}`, b)),
  propose: async (id: string, office_id: string): Promise<LibItem> => normalizeItem(await call<unknown>("POST", `${base}/${encodeURIComponent(id)}/propose`, { office_id })),
  publish: async (id: string): Promise<LibItem> => normalizeItem(await call<unknown>("POST", `${base}/${encodeURIComponent(id)}/publish`, {})),
  archive: async (id: string): Promise<LibItem> => normalizeItem(await call<unknown>("DELETE", `${base}/${encodeURIComponent(id)}`)),
  /** One more use is counted (the lead sees which ones work). */
  use: async (id: string): Promise<LibItem> => normalizeItem(await call<unknown>("POST", `${base}/${encodeURIComponent(id)}/use`, {})),
};
