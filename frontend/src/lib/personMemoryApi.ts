import { call, ApiError } from "./api";
import { MOCK } from "./config";
import { emptyMemory, type PersonMemory, type PersonNote } from "./personMemoryLogic";

/** Contract: backend/internal/api/offices_person_memory.go (/api/v1/memory/me) and offices_notes.go (/memory/notes). */

// Demo (dev:mock): one person with a couple of memories and a department note, kept while the page lives.
let demo: PersonMemory | null = null;
function demoState(): PersonMemory {
  if (!demo) {
    const ago = (h: number) => new Date(Date.now() - h * 3600_000).toISOString();
    demo = {
      ...emptyMemory(),
      notes: [
        { id: "pm1", text: "Prefiero las respuestas cortas y en viñetas.", created_at: ago(30), agent_id: "a-asistente", agent_name: "Sofía" },
        { id: "pm2", text: "Firmo mis correos como «Lic. Rivas».", created_at: ago(200) },
      ],
      shared: [
        { scope: "office", office_id: "d-rrhh", office_name: "Recursos Humanos", notes: [{ id: "sh1", text: "Las vacaciones se piden con 15 días de anticipación.", created_at: ago(500), author_name: "Marta" }] },
        { scope: "company", notes: [{ id: "sh2", text: "El horario de la oficina es de 9 a 18 h.", created_at: ago(900), author_name: "Dirección" }] },
      ],
    };
  }
  return demo;
}
const mockErr = (status: number) => new ApiError(`mock -> ${status}`, status);

export const personMemoryApi = {
  get: async (): Promise<PersonMemory> => {
    if (MOCK) { const d = demoState(); return { ...d, notes: [...d.notes] }; }
    const r = await call<Partial<PersonMemory>>("GET", "/memory/me");
    return { enabled: r.enabled !== false, can_write: r.can_write === true, notes: r.notes ?? [], shared: r.shared ?? [] };
  },
  setEnabled: async (enabled: boolean): Promise<void> => {
    if (MOCK) { demoState().enabled = enabled; return; }
    await call("PUT", "/memory/me", { enabled });
  },
  add: async (text: string, agentId?: string): Promise<PersonNote> => {
    if (MOCK) {
      const d = demoState();
      if (!d.enabled) throw mockErr(409);
      const n: PersonNote = { id: `pm${Date.now()}`, text: text.trim(), created_at: new Date().toISOString() };
      d.notes = [n, ...d.notes];
      return n;
    }
    return call<PersonNote>("POST", "/memory/notes", { scope: "person", text, agent_id: agentId ?? "" });
  },
  edit: async (id: string, text: string): Promise<PersonNote> => {
    if (MOCK) {
      const d = demoState();
      const n = d.notes.find((x) => x.id === id);
      if (!n) throw mockErr(404);
      n.text = text.trim(); n.edited_at = new Date().toISOString();
      return n;
    }
    return call<PersonNote>("PATCH", `/memory/notes/${encodeURIComponent(id)}`, { text });
  },
  remove: async (id: string): Promise<void> => {
    if (MOCK) { const d = demoState(); d.notes = d.notes.filter((x) => x.id !== id); return; }
    await call("DELETE", `/memory/notes/${encodeURIComponent(id)}`);
  },
  clear: async (): Promise<number> => {
    if (MOCK) { const d = demoState(); const c = d.notes.length; d.notes = []; return c; }
    const r = await call<{ removed?: number }>("DELETE", "/memory/me/notes");
    return r.removed ?? 0;
  },
};
