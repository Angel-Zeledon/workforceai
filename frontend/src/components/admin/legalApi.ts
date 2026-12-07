import { API_URL, MOCK } from "@/lib/config";
import { authFetch } from "@/lib/session";
import { GovError, req } from "./governanceApi";

/** Contract: backend/internal/governance/legal_http.go (legal holds and the compliance search and export). */

export type HoldScope = "org" | "department" | "person";
export interface LegalHold {
  id: string; scope: HoldScope; target: string; target_label: string; reason: string; date: string;
  opened_by: string; opened_at: string; closed_by?: string; closed_at?: string; close_note?: string;
}
export interface ComplianceAccess { can_export: boolean; can_delegate: boolean; delegates: string[] }
export interface ComplianceQuery { person: string; department: string; from: string; to: string; text: string; kinds: string[] }
export type Record_ = Record<string, string>;
export interface ComplianceSummary { counts: Record<string, number>; preview: Record<string, Record_[]>; too_large: string[]; limit: number }

/* ---- demo (MOCK): everything lives in this tab, nothing is stored ---- */
const demo = { holds: [] as LegalHold[], delegates: [] as string[], seq: 0 };
const demoRows: Record<string, Record_[]> = {
  conversations: [
    { fecha: "2026-11-03T10:12:00Z", conversacion: "agent:ventas", de: "user", para: "ventas", autor: "Marta", tipo: "chat", oficina: "ventas", texto: "¿Cómo va el contrato con Acme?" },
    { fecha: "2026-11-04T09:00:00Z", conversacion: "office", de: "contabilidad", para: "user", autor: "", tipo: "chat", oficina: "", texto: "El cierre de octubre está listo." },
  ],
  requests: [{ fecha: "2026-11-03T10:15:00Z", id: "rq-1", estado: "done", oficina: "ventas", costo_usd: "0.12", texto: "Prepara la propuesta para Acme" }],
  approvals: [{ fecha: "2026-11-03T11:00:00Z", id: "ap-1", agente: "ventas", accion: "email.send", titulo: "Enviar la propuesta", estado: "approved" }],
  audit: [{ fecha: "2026-11-03T11:01:00Z", actor: "marta", accion: "approval.approved", entidad: "approval", id_entidad: "ap-1", detalle: "" }],
};

function mockSearch(q: ComplianceQuery): ComplianceSummary {
  const text = q.text.trim().toLowerCase();
  const kinds = q.kinds.length ? q.kinds : Object.keys(demoRows);
  const counts: Record<string, number> = {}; const preview: Record<string, Record_[]> = {};
  for (const k of kinds) {
    const rows = demoRows[k].filter((r) => !text || Object.values(r).join(" ").toLowerCase().includes(text));
    counts[k] = rows.length; preview[k] = rows;
  }
  return { counts, preview, too_large: [], limit: 20000 };
}

export const legalApi = {
  holds: async (): Promise<LegalHold[]> => (MOCK ? [...demo.holds].reverse() : (await req<{ holds: LegalHold[] }>("GET", "/governance/legal-holds")).holds),
  openHold: async (b: { scope: HoldScope; target: string; reason: string; date: string }): Promise<LegalHold> => {
    if (!MOCK) return req<LegalHold>("POST", "/governance/legal-holds", b);
    const h: LegalHold = { id: `lh_${++demo.seq}`, scope: b.scope, target: b.target, target_label: b.target, reason: b.reason, date: b.date || new Date().toISOString().slice(0, 10), opened_by: "owner", opened_at: new Date().toISOString() };
    demo.holds.push(h);
    return h;
  },
  closeHold: async (id: string, note: string): Promise<void> => {
    if (!MOCK) { await req("POST", `/governance/legal-holds/${encodeURIComponent(id)}/close`, { note }); return; }
    const h = demo.holds.find((x) => x.id === id);
    if (h) { h.closed_at = new Date().toISOString(); h.closed_by = "owner"; h.close_note = note; }
  },
  access: async (): Promise<ComplianceAccess> => (MOCK ? { can_export: true, can_delegate: true, delegates: [...demo.delegates] } : req<ComplianceAccess>("GET", "/governance/compliance/access")),
  setDelegates: async (ids: string[]): Promise<void> => {
    if (MOCK) { demo.delegates = ids; return; }
    await req("PUT", "/governance/compliance/delegates", { user_ids: ids });
  },
  search: async (q: ComplianceQuery): Promise<ComplianceSummary> => (MOCK ? mockSearch(q) : req<ComplianceSummary>("POST", "/governance/compliance/search", q)),
  /** Downloads the ZIP with the token (POST: the filters travel in the body). */
  exportZip: async (q: ComplianceQuery): Promise<void> => {
    let blob: Blob; let name = "cumplimiento.zip";
    if (MOCK) {
      blob = new Blob([JSON.stringify(mockSearch(q), null, 1)], { type: "application/zip" });
    } else {
      const res = await authFetch(`${API_URL}/governance/compliance/export`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(q), cache: "no-store" });
      if (!res.ok) throw new GovError(res.status, `export -> ${res.status}`);
      blob = await res.blob();
      name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? name;
    }
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};
