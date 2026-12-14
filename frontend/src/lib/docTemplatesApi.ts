import { call } from "./api";
import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";
import type { CheckResult, DocTemplate, GlossaryPack, GlossaryTerm, GlossaryView, ImportResult, Mapping, TemplateScope, TemplateStatus, TemplateVersion } from "./docTemplatesLogic";

/** Contract: backend/internal/api/doc_templates.go. Uploads are multipart; the server decides who reads and who writes. */
async function upload<T>(path: string, fd: FormData): Promise<T> {
  if (MOCK) throw new Error("mock");
  const res = await authFetch(`${API_URL}${path}`, { method: "POST", body: fd, cache: "no-store" });
  const text = await res.text();
  if (!res.ok) {
    let body: unknown;
    try { body = JSON.parse(text); } catch { /* no body */ }
    const code = typeof (body as { code?: unknown })?.code === "string" ? (body as { code: string }).code : undefined;
    const { ApiError } = await import("./api");
    throw new ApiError(`POST ${path} -> ${res.status}`, res.status, code, body);
  }
  return (text ? JSON.parse(text) : {}) as T;
}

const rows = <T>(x: unknown): T[] => (Array.isArray(x) ? (x as T[]) : []);
const e = encodeURIComponent;

export const docTemplatesApi = {
  list: async (scope: TemplateScope, ref = ""): Promise<DocTemplate[]> => rows<DocTemplate>(MOCK ? [] : await call("GET", `/doc-templates?scope=${scope}&ref=${e(ref)}`)),
  get: (id: string) => call<DocTemplate>("GET", `/doc-templates/${e(id)}`),
  upload: (file: File, o: { scope: TemplateScope; ref: string; name: string; description: string; uses: string[] }) => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    fd.append("scope", o.scope); fd.append("ref", o.ref); fd.append("name", o.name); fd.append("description", o.description); fd.append("uses", JSON.stringify(o.uses));
    return upload<DocTemplate>("/doc-templates", fd);
  },
  newVersion: (id: string, file: File, note: string) => {
    const fd = new FormData();
    fd.append("file", file, file.name); fd.append("note", note);
    return upload<DocTemplate>(`/doc-templates/${e(id)}/versions`, fd);
  },
  update: (id: string, patch: { name?: string; description?: string; uses?: string[]; status?: TemplateStatus }) => call<DocTemplate>("PUT", `/doc-templates/${e(id)}`, patch),
  confirm: (id: string, mapping: Mapping) => call<DocTemplate>("PUT", `/doc-templates/${e(id)}/mapping`, { mapping }),
  versions: async (id: string) => rows<TemplateVersion>(await call("GET", `/doc-templates/${e(id)}/versions`)),
  check: (id: string, input: { values?: Record<string, unknown>; tables?: Record<string, Record<string, unknown>[]> }) => call<CheckResult>("POST", `/doc-templates/${e(id)}/check`, input),
  download: async (t: { id: string; file_name: string }, version = 0) => {
    const res = await authFetch(`${API_URL}/doc-templates/${e(t.id)}/download${version ? `?version=${version}` : ""}`, { cache: "no-store" });
    if (!res.ok) throw new Error("download");
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url; a.download = t.file_name || "plantilla"; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  },
};

export const glossaryApi = {
  get: (scope: string, ref = "") => call<GlossaryView>("GET", `/glossary?scope=${scope}&ref=${e(ref)}`),
  save: (scope: string, ref: string, t: { id?: string; term: string; definition: string; country: string; aliases: string[]; forbidden: string[] }) => call<GlossaryTerm>("POST", "/glossary/terms", { scope, ref, ...t }),
  remove: (scope: string, ref: string, id: string) => call<{ ok: boolean }>("DELETE", `/glossary/terms/${e(id)}?scope=${scope}&ref=${e(ref)}`),
  import: (scope: string, ref: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file, file.name); fd.append("scope", scope); fd.append("ref", ref);
    return upload<ImportResult>("/glossary/import", fd);
  },
  starters: async () => rows<GlossaryPack>(await call("GET", "/glossary/starters")),
  loadStarter: (scope: string, ref: string, pack: string) => call<{ added: number; skipped: number }>("POST", "/glossary/starters", { scope, ref, pack }),
  countries: (scope: string, ref: string, countries: string[]) => call<{ countries: string[] }>("PUT", "/glossary/countries", { scope, ref, countries }),
};
