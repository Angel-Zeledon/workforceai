import { API_URL, MOCK } from "./config";
import { call } from "./api";
import { authFetch } from "./session";
import type { Change, Clause, DeckTemplate, Playbook, PlaybookVersionRow } from "./docAssetsLogic";

/** Playbook and PowerPoint template of a department, and the tracked changes of a Word file.
 *  Contract: backend/internal/api/docassets.go. The server decides who sees and who changes; the screen only presents. */
const dept = (id: string) => encodeURIComponent(id || "general");

export const docAssetsApi = {
  playbook: (office: string) =>
    MOCK ? Promise.resolve({ playbook: null, versions: [], can_manage: true } as PlaybookReply)
      : call<PlaybookReply>("GET", `/offices/${dept(office)}/playbook`),
  savePlaybook: (office: string, body: { name: string; note: string; clauses: Clause[] }) =>
    call<{ playbook: Playbook }>("PUT", `/offices/${dept(office)}/playbook`, body).then((r) => r.playbook),
  playbookVersion: (office: string, n: number) => call<{ playbook: Playbook }>("GET", `/offices/${dept(office)}/playbook/versions/${n}`).then((r) => r.playbook),
  template: (office: string) =>
    MOCK ? Promise.resolve({ template: null, can_manage: true } as TemplateReply) : call<TemplateReply>("GET", `/offices/${dept(office)}/deck-template`),
  uploadTemplate: async (office: string, file: File): Promise<DeckTemplate> => {
    const fd = new FormData();
    fd.append("file", file);
    const res = await authFetch(`${API_URL}/offices/${dept(office)}/deck-template`, { method: "PUT", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data?.error || "upload");
    return data.template as DeckTemplate;
  },
  deleteTemplate: (office: string) => call<void>("DELETE", `/offices/${dept(office)}/deck-template`),

  changes: (fileId: string, version = 0) =>
    MOCK ? Promise.resolve([] as Change[]) : call<{ changes: Change[] }>("GET", `/drive/files/${encodeURIComponent(fileId)}/changes?version=${version}`).then((r) => r.changes ?? []),
  resolve: (fileId: string, action: "accept" | "reject", ids: number[] = []) =>
    call<{ resolved: number }>("POST", `/drive/files/${encodeURIComponent(fileId)}/changes/resolve`, { action, ids }),
};

export interface PlaybookReply { playbook: Playbook | null; versions: PlaybookVersionRow[]; can_manage: boolean }
export interface TemplateReply { template: DeckTemplate | null; can_manage: boolean }
