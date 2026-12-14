/**
 * Client of "Crear un agente" and of the importer (backend/internal/api/agent_builder.go). In mock mode
 * (NEXT_PUBLIC_MOCK=true) a small in-memory version answers.
 */
import { ApiError, call } from "./api";
import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";
import { blankSpec, importQuery, type BuilderOffice, type Draft, type ImportFormat, type ImportResult, type Options, type Spec } from "./agentBuilderLogic";

export type { BuilderOffice, Draft, ImportResult, Options, Spec } from "./agentBuilderLogic";

const enc = encodeURIComponent;

/** The server sends null for an empty list: the screens always get arrays. */
export function fixDraft(d: Draft): Draft {
  const s = d.spec ?? blankSpec();
  return {
    ...d,
    spec: { ...blankSpec(), ...s, starters: s.starters ?? [], folders: s.folders ?? [], tools: s.tools ?? [], audience: { mode: s.audience?.mode ?? "department", people: s.audience?.people ?? [] } },
    knowledge: d.knowledge ?? [], proposed_connections: d.proposed_connections ?? [], unmapped: d.unmapped ?? [], findings: d.findings ?? [], problems: d.problems ?? [],
  };
}

const real = {
  offices: () => call<{ offices: BuilderOffice[] }>("GET", "/agent-builder/offices").then((r) => r.offices ?? []),
  options: (office: string) => call<Options>("GET", `/agent-builder/offices/${enc(office)}/options`),
  list: (office = "") => call<{ drafts: Draft[] }>("GET", `/agent-builder/drafts${office ? `?office_id=${enc(office)}` : ""}`).then((r) => (r.drafts ?? []).map(fixDraft)),
  get: (id: string) => call<Draft>("GET", `/agent-builder/drafts/${enc(id)}`).then(fixDraft),
  create: (office: string, spec: Spec) => call<Draft>("POST", "/agent-builder/drafts", { office_id: office, spec }).then(fixDraft),
  update: (id: string, spec: Spec) => call<Draft>("PUT", `/agent-builder/drafts/${enc(id)}`, { spec }).then(fixDraft),
  preview: (id: string, prompt: string) => call<{ output: string; would_use: string[]; previews_left: number }>("POST", `/agent-builder/drafts/${enc(id)}/preview`, { prompt }),
  propose: (id: string) => call<Draft>("POST", `/agent-builder/drafts/${enc(id)}/propose`, {}).then(fixDraft),
  finish: (id: string) => call<Draft>("POST", `/agent-builder/drafts/${enc(id)}/finish`, {}).then(fixDraft),
  approve: (id: string, note = "") => call<Draft>("POST", `/agent-builder/drafts/${enc(id)}/approve`, { note }).then(fixDraft),
  reject: (id: string, note = "") => call<Draft>("POST", `/agent-builder/drafts/${enc(id)}/reject`, { note }).then(fixDraft),
  tick: (id: string, n: number, done: boolean) => call<Draft>("PUT", `/agent-builder/drafts/${enc(id)}/knowledge/${n}`, { done }).then(fixDraft),
  /** The file travels as it is (text); nothing of it is read by the browser beyond its size. */
  importFile: async (office: string, format: ImportFormat, file: File): Promise<ImportResult> => {
    const res = await authFetch(`${API_URL}/agent-builder/import?${importQuery(office, format)}`, { method: "POST", body: file, headers: { "Content-Type": "application/octet-stream" }, cache: "no-store" });
    const text = await res.text();
    let parsed: { code?: string; drafts?: Draft[]; unmapped?: [] ; format?: string } = {};
    try { parsed = JSON.parse(text); } catch { /* no JSON body */ }
    if (!res.ok) throw new ApiError(`POST /agent-builder/import -> ${res.status}`, res.status, typeof parsed.code === "string" ? parsed.code : undefined, parsed);
    return { format: String(parsed.format ?? ""), drafts: (parsed.drafts ?? []).map(fixDraft), unmapped: parsed.unmapped ?? [] };
  },
};

function mock(): typeof real {
  const drafts = new Map<string, Draft>();
  let n = 0;
  const base = (id: string, office: string, spec: Spec): Draft => fixDraft({
    id, office_id: office, office_name: "Legal", spec, origin: "builder", status: "draft", knowledge: [], proposed_connections: [], unmapped: [], findings: [],
    created_by: "me", previews: 0, problems: [], blocked: false, can_edit: true, can_propose: true, can_finish: true, can_decide: false,
  });
  const put = (d: Draft) => { drafts.set(d.id, d); return d; };
  return {
    offices: async () => [{ id: "legal", name: "Legal", leads: true }],
    options: async () => ({
      tools: [
        { connection_id: "c1", capability: "files.read", provider: "drive", label: "Archivos · files.read", class: "READ" },
        { connection_id: "c1", capability: "mail.draft", provider: "mail", label: "Correo · mail.draft", class: "DRAFT" },
        { connection_id: "c2", capability: "crm.update", provider: "crm", label: "CRM · crm.update", class: "WRITE" },
      ],
      folders: [{ id: "/Oficinas/legal", name: "Legal" }, { id: "/Oficinas/legal/Contratos", name: "Contratos" }],
      ceiling: { max_level: "", default_level: "" }, templates: [{ id: "assistant", title: { es: "Asistente", en: "Assistant", pt: "Assistente" } }],
      limits: { name: 60, title: 80, purpose: 600, instructions: 8000, starters: 8, starter: 300, previews: 20, preview_text: 2000, import_bytes: 2097152, import_agents: 100 },
    }),
    list: async () => [...drafts.values()],
    get: async (id) => drafts.get(id)!,
    create: async (office, spec) => put(base(`agd_${++n}`, office, spec)),
    update: async (id, spec) => put({ ...drafts.get(id)!, spec, status: "draft" }),
    preview: async (_id, prompt) => ({ output: `Respuesta de práctica a: ${prompt}`, would_use: [], previews_left: 19 }),
    propose: async (id) => put({ ...drafts.get(id)!, status: "proposed", can_edit: false, can_propose: false, can_finish: false }),
    finish: async (id) => put({ ...drafts.get(id)!, status: "created", agent_id: "legal_2", can_edit: false, can_propose: false, can_finish: false }),
    approve: async (id) => put({ ...drafts.get(id)!, status: "created", agent_id: "legal_2", can_decide: false }),
    reject: async (id, note = "") => put({ ...drafts.get(id)!, status: "rejected", note, can_decide: false }),
    tick: async (id, i, done) => { const d = drafts.get(id)!; return put({ ...d, knowledge: d.knowledge.map((k, j) => (j === i ? { ...k, done } : k)) }); },
    importFile: async (office, _format, file) => {
      const d = put({ ...base(`agd_${++n}`, office, { ...blankSpec(), name: file.name.replace(/\.[^.]+$/, ""), purpose: "Importado", instructions: "Instrucciones importadas." }), origin: "import:custom_gpt",
        knowledge: [{ name: "politicas.pdf", done: false }], unmapped: [{ code: "model_ignored", field: "model" }], proposed_connections: [{ name: "ERP: listOrders", source: "openapi", host: "erp.example.com", method: "GET", risk: "READ", status: "needs_admin_approval" }] });
      return { format: "custom_gpt", drafts: [d], unmapped: [] };
    },
  };
}

export const agentBuilderApi: typeof real = MOCK ? mock() : real;
