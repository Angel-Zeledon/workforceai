/**
 * Projects API layer. In mock mode it talks to ./mock; otherwise it calls the REST endpoints of the spec
 * (docs/architecture/workflow-visualization.md sec. 7.4). The backend does not implement them yet: the missing
 * endpoints are listed in that document ("Frontend delivery status").
 */
import { API_URL, MOCK } from "../config";
import { authFetch } from "../session";
import { useCurrentOfficeStore } from "../currentOffice";
import { ALL_OFFICES } from "../currentOfficeLogic";
import { afterRequest, noteDecision } from "../firstSteps";
import type { StandingApproval } from "../types";
import type {
  ControlAction, LaunchBody, ProjectInputs, NewProjectBody, PlanChange, PlanChangeOp, PlanOp, ProjectDetail, ProjectEstimate, ProjectHealth, ProjectSummary, ProjectTemplate,
  SaveTemplateOpts, TemplateInput, TemplatePreview, TemplatePreviewRequest, TemplateValidation, TemplateVersionInfo,
} from "./types";

/** HTTP error that keeps the server message ({"error": "..."}), where limits carry "limit_exceeded: <code>". */
export class ApiError extends Error {
  constructor(message: string, public status: number, public detail: string) { super(message); }
}

/** "max_nodes_per_project" | "max_children_per_group" | "max_active_projects" | null */
export function limitCode(err: unknown): string | null {
  const m = err instanceof ApiError ? /limit_exceeded: (\w+)/.exec(err.detail) : null;
  return m ? m[1] : null;
}

/** HTTP status of a failed call (ApiError or the mock's equivalent), 0 when unknown */
export const httpStatus = (err: unknown): number => (typeof (err as { status?: unknown })?.status === "number" ? (err as { status: number }).status : 0);
/** server message of a failed call */
export const errorDetail = (err: unknown): string => String((err as { detail?: unknown })?.detail ?? "");

async function http<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await authFetch(`${API_URL}${path}`, {
    method, cache: "no-store",
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = "";
    try { detail = String(JSON.parse(await res.text())?.error ?? ""); } catch { /* not JSON */ }
    throw new ApiError(`${method} ${path} -> ${res.status}`, res.status, detail);
  }
  const text = await res.text();
  afterRequest(method, path);
  return (text ? JSON.parse(text) : {}) as T;
}
const items = <T,>(x: any): T[] => (Array.isArray(x) ? x : Array.isArray(x?.items) ? x.items : []);
const mock = async () => (await import("./mock")).projectsMock;
/** Demo plan changes (lib/mock/plan-changes-mock.ts): one agent proposal per launched project, decided by a person. */
let planChanges: import("../mock/plan-changes-mock").MockPlanChanges | null = null;
const mockChanges = async () => {
  if (!planChanges) {
    const [{ MockPlanChanges }, { tr }] = await Promise.all([import("../mock/plan-changes-mock"), import("../i18n-core")]);
    planChanges = new MockPlanChanges((k, v) => tr(k, v));
  }
  return planChanges;
};

export const projectsApi = {
  list: async (): Promise<ProjectSummary[]> => (MOCK ? (await mock()).list() : items<ProjectSummary>(await http("GET", "/projects"))),
  /** Mock: full detail. Real backend: GET /projects/{id}/snapshot?depth=full (header + objectives + nodes + approvals). */
  get: async (id: string): Promise<ProjectDetail> => (MOCK ? (await mock()).get(id) : http("GET", `/projects/${id}/snapshot?depth=full`)),
  /** The project's standing approvals ("always allow"), history included. The mock has none. */
  standing: async (id: string): Promise<StandingApproval[]> => (MOCK ? [] : items<StandingApproval>(await http("GET", `/projects/${id}/standing-approvals`))),
  revokeStanding: async (id: string, sid: string): Promise<StandingApproval | null> => (MOCK ? null : http("DELETE", `/projects/${id}/standing-approvals/${sid}`)),
  health: async (id: string): Promise<ProjectHealth | null> => (MOCK ? (await mock()).health(id) : http("GET", `/projects/${id}/health`)),
  createDraft: async (b: NewProjectBody): Promise<{ project_id: string }> => {
    // the project belongs to the office on screen (QA case 38: the Projects page created office-less projects)
    const office = useCurrentOfficeStore.getState().stored;
    const body = office && office !== ALL_OFFICES && !b.office_id ? { ...b, office_id: office } : b;
    return MOCK ? (await mock()).createDraft(body) : http("POST", "/projects/draft", body);
  },
  patchPlan: async (id: string, ops: PlanOp[]) => (MOCK ? (await mock()).patchPlan(id, ops) : http("PATCH", `/projects/${id}/plan`, { ops })),
  estimate: async (id: string): Promise<{ estimate: ProjectEstimate }> => (MOCK ? { estimate: (await mock().then((m) => m.get(id))).estimate! } : http("POST", `/projects/${id}/estimate`)),
  launch: async (id: string, b: LaunchBody) => (MOCK ? (await mock()).launch(id, b) : http("POST", `/projects/${id}/launch`, b)),
  // ---- H1: inputs of a draft (the mock has none: its templates declare no inputs) ----
  inputs: async (id: string): Promise<ProjectInputs | null> => (MOCK ? null : http("GET", `/projects/${id}/inputs`)),
  uploadInput: async (id: string, key: string, file: File): Promise<ProjectInputs> => {
    const path = `/projects/${id}/inputs/${key}/upload?name=${encodeURIComponent(file.name)}`;
    const res = await authFetch(`${API_URL}${path}`, { method: "PUT", cache: "no-store", headers: { "Content-Type": file.type || "application/octet-stream" }, body: file });
    if (!res.ok) {
      let detail = "", code = "";
      try { const j = JSON.parse(await res.text()); detail = String(j?.error ?? ""); code = String(j?.code ?? ""); } catch { /* not JSON */ }
      throw new ApiError(`PUT ${path} -> ${res.status}`, res.status, code || detail);
    }
    return res.json();
  },
  linkInput: async (id: string, key: string, paths: string[]): Promise<ProjectInputs> => http("POST", `/projects/${id}/inputs/${key}/link`, { paths }),
  setInputValue: async (id: string, key: string, value: string): Promise<ProjectInputs> => http("PUT", `/projects/${id}/inputs/${key}/value`, { value }),
  removeInputFile: async (id: string, key: string, path: string): Promise<ProjectInputs> => http("DELETE", `/projects/${id}/inputs/${key}/files?path=${encodeURIComponent(path)}`),
  useDemoInputs: async (id: string): Promise<ProjectInputs> => http("POST", `/projects/${id}/inputs/demo`),
  control: async (id: string, action: ControlAction) => (MOCK ? (await mock()).control(id, action) : http("POST", `/projects/${id}/control`, { action })),
  retryNode: async (id: string, nodeId: string) => (MOCK ? (await mock()).retryNode(id, nodeId) : http("POST", `/projects/${id}/nodes/${nodeId}/retry`)),
  skipNode: async (id: string, nodeId: string, reason: string) => (MOCK ? (await mock()).skipNode(id, nodeId, reason) : http("POST", `/projects/${id}/nodes/${nodeId}/skip`, { reason })),
  /** Q2 plan changes: agents only propose; a human decides. */
  listChanges: async (id: string): Promise<PlanChange[]> => (MOCK ? (await mockChanges()).list(await (await mock()).get(id)) : items<PlanChange>(await http("GET", `/projects/${id}/plan-changes`))),
  proposeChange: async (id: string, reason: string, ops: PlanChangeOp[]): Promise<PlanChange | null> => (MOCK ? (await mockChanges()).propose(await (await mock()).get(id), reason, ops) : http("POST", `/projects/${id}/plan-changes`, { reason, ops })),
  decideChange: async (id: string, changeId: string, decision: "approve" | "reject"): Promise<PlanChange | null> => (MOCK ? (await mockChanges()).decide(id, changeId, decision) : http("POST", `/projects/${id}/plan-changes/${changeId}/${decision}`, {})),
  replanNode: async (id: string, nodeId: string): Promise<PlanChange | null> => (MOCK ? null : http("POST", `/projects/${id}/nodes/${nodeId}/replan`)),
  setBudget: async (id: string, usd: number) => (MOCK ? (await mock()).setBudget(id, usd) : http("PUT", `/projects/${id}/budget`, { budget_usd: usd })),
  decide: async (pid: string, approvalId: string, decision: "approve" | "reject") =>
    MOCK ? (await mock()).decide(pid, approvalId, decision).then((r) => { noteDecision(); return r; }) : http("POST", `/approvals/${approvalId}/decision`, { decision }),
  decideBatch: async (pid: string, b: { action: string; decision: "approve" | "reject"; expected_count: number; include_high?: boolean }) =>
    MOCK ? (await mock()).decideBatch(pid, b).then((r) => { noteDecision(); return r; }) : http("POST", "/approvals/batch", { filter: { project_id: pid, action: b.action }, decision: b.decision, expected_count: b.expected_count, include_high: b.include_high }),
  templates: async (): Promise<ProjectTemplate[]> => (MOCK ? (await mock()).templates() : items<ProjectTemplate>(await http("GET", "/project-templates"))),
  saveAsTemplate: async (id: string, opts?: SaveTemplateOpts): Promise<ProjectTemplate> => (MOCK ? (await mock()).saveAsTemplate(id, opts) : http("POST", `/projects/${id}/save-as-template`, opts ?? {})),
  // ---- customizable templates (library, builder, versions) ----
  getTemplate: async (id: string): Promise<ProjectTemplate> => (MOCK ? (await mock()).getTemplate(id) : http("GET", `/project-templates/${id}`)),
  createTemplate: async (b: TemplateInput): Promise<ProjectTemplate> => (MOCK ? (await mock()).createTemplate(b) : http("POST", "/project-templates", b)),
  updateTemplate: async (id: string, b: TemplateInput): Promise<ProjectTemplate> => (MOCK ? (await mock()).updateTemplate(id, b) : http("PUT", `/project-templates/${id}`, b)),
  deleteTemplate: async (id: string): Promise<void> => { if (MOCK) await (await mock()).deleteTemplate(id); else await http("DELETE", `/project-templates/${id}`); },
  duplicateTemplate: async (id: string, name?: string): Promise<ProjectTemplate> => (MOCK ? (await mock()).duplicateTemplate(id, name) : http("POST", `/project-templates/${id}/duplicate`, name ? { name } : {})),
  templateVersions: async (id: string): Promise<TemplateVersionInfo[]> => (MOCK ? (await mock()).templateVersions(id) : items<TemplateVersionInfo>(await http("GET", `/project-templates/${id}/versions`))),
  restoreTemplate: async (id: string, version: number): Promise<ProjectTemplate> => (MOCK ? (await mock()).restoreTemplate(id, version) : http("POST", `/project-templates/${id}/versions/${version}/restore`, {})),
  validateTemplate: async (b: TemplateInput): Promise<TemplateValidation> => (MOCK ? (await mock()).validateTemplate(b) : http("POST", "/project-templates/validate", b)),
  previewTemplate: async (r: TemplatePreviewRequest): Promise<TemplatePreview> => {
    const p: TemplatePreview = MOCK ? await (await mock()).previewTemplate(r) : await http<TemplatePreview>("POST", "/project-templates/preview", r);
    return { ...p, agents: p.agents ?? [], issues: p.issues ?? [] }; // an invalid template comes without lists
  },
};
