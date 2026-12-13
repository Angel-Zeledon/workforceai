import { MOCK } from "./config";
import { call } from "./api";
import { mappingBody, type DirMapping, type DirSettings, type DirView } from "./directoryLogic";

/** «Directorio». Contract: backend/internal/api/directory.go. Only the platform administration (TI) may use it; the server decides. */

const mockView: DirView = {
  settings: { department_claim: "department", manager_claim: "manager" },
  mappings: [{ key: "legal", label: "Legal", office_id: "legal", ignored: false }],
  queue: [{ key: "compras globales", label: "Compras globales", people: ["u_ana", "u_luis"] }],
  people: [],
};

export const directoryApi = {
  get: async (): Promise<DirView> => (MOCK ? structuredClone(mockView) : call<DirView>("GET", "/directory")),
  saveSettings: async (s: DirSettings): Promise<DirSettings> => {
    if (MOCK) { mockView.settings = { ...s }; return { ...s }; }
    return call<DirSettings>("PUT", "/directory/settings", s);
  },
  map: async (label: string, choice: string): Promise<DirMapping> => {
    const body = mappingBody(label, choice);
    if (MOCK) {
      const key = body.label.toLowerCase();
      const m: DirMapping = { key, ...body };
      mockView.mappings = [...mockView.mappings.filter((x) => x.key !== key), m];
      mockView.queue = mockView.queue.filter((q) => q.key !== key);
      return m;
    }
    return call<DirMapping>("PUT", "/directory/mappings", body);
  },
  unmap: async (key: string): Promise<void> => {
    if (MOCK) { mockView.mappings = mockView.mappings.filter((x) => x.key !== key); return; }
    await call("DELETE", `/directory/mappings/${encodeURIComponent(key)}`);
  },
};
