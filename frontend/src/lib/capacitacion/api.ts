// Client of /api/v1/academy (contract: docs/superpowers/specs/2026-12-06-capacitacion-y-certificaciones-design.md).
// In demo (mock) mode the answers are simulated in this browser (mock.ts), so every screen can be seen without a backend.
import { API_URL, MOCK } from "../config";
import { authFetch } from "../session";
import { clockOffset } from "./logic";
import type { AcademyMe, CertInfo, Exam, ExamResult, PublicCertificate, TeamRow, TrainingState } from "./types";

/** (server now - this device's now) from the last answer: the exam clock follows the server, not the device. */
let serverOffset = 0;
export const getServerOffset = () => serverOffset;

async function http<T>(method: string, path: string, body?: unknown, signed = true): Promise<T> {
  const init: RequestInit = { method, cache: "no-store", headers: body !== undefined ? { "Content-Type": "application/json" } : undefined, body: body !== undefined ? JSON.stringify(body) : undefined };
  const res = signed ? await authFetch(`${API_URL}${path}`, init) : await fetch(`${API_URL}${path}`, init);
  serverOffset = clockOffset(res.headers.get("Date"), Date.now()) || serverOffset;
  const text = await res.text();
  let data: unknown = {};
  try { data = text ? JSON.parse(text) : {}; } catch { /* not JSON */ }
  if (!res.ok) {
    const d = (data ?? {}) as { error?: { code?: string } | string; retry_at?: string; code?: string };
    const code = typeof d.error === "object" ? d.error?.code : d.code;
    throw Object.assign(new Error(`${method} ${path} -> ${res.status}`), { status: res.status, code, retry_at: d.retry_at });
  }
  return data as T;
}

const mock = async () => (await import("./mock")).academyMock;
const enc = encodeURIComponent;

export const academyApi = {
  certifications: async (): Promise<CertInfo[]> => (MOCK ? (await mock()).certifications() : http("GET", "/academy/certifications", undefined, false)),
  certificate: async (code: string): Promise<PublicCertificate | null> => {
    if (MOCK) return (await mock()).certificate(code);
    try { return await http<PublicCertificate>("GET", `/academy/certificates/${enc(code)}`, undefined, false); } catch (e) { if ((e as { status?: number }).status === 404) return null; throw e; }
  },
  me: async (): Promise<AcademyMe> => (MOCK ? (await mock()).me() : http("GET", "/academy/me")),
  setProgress: async (unit: string, done: boolean): Promise<void> => { if (MOCK) return (await mock()).setProgress(unit, done); await http("PUT", "/academy/progress", { unit, done }); },
  startExam: async (cert: string): Promise<Exam> => (MOCK ? (await mock()).startExam(cert) : http("POST", "/academy/exams", { cert })),
  saveAnswers: async (id: string, answers: (number | null)[]): Promise<void> => { if (MOCK) return (await mock()).saveAnswers(id, answers); await http("PUT", `/academy/exams/${enc(id)}/answers`, { answers }); },
  submit: async (id: string, answers: (number | null)[]): Promise<ExamResult> => (MOCK ? (await mock()).submit(id, answers) : http("POST", `/academy/exams/${enc(id)}/submit`, { answers })),
  team: async (): Promise<TeamRow[]> => (MOCK ? (await mock()).team() : (await http<{ rows: TeamRow[] }>("GET", "/academy/team")).rows ?? []),
  /** Records the constancia de formación (or the review of what changed); the server checks that every unit is done. */
  completeTraining: async (): Promise<TrainingState> => (MOCK ? (await mock()).completeTraining() : http("POST", "/academy/training/complete", {})),
  /** The training records by department for HR (UTF-8 with BOM), as a Blob to download. */
  trainingCsv: async (): Promise<Blob> => {
    if (MOCK) return (await mock()).trainingCsv();
    const res = await authFetch(`${API_URL}/academy/team/training.csv`, { cache: "no-store" });
    if (!res.ok) throw Object.assign(new Error(`GET /academy/team/training.csv -> ${res.status}`), { status: res.status });
    return res.blob();
  },
  /** The CSV the server builds (UTF-8 with BOM), as a Blob to download. */
  teamCsv: async (): Promise<Blob> => {
    if (MOCK) return (await mock()).teamCsv();
    const res = await authFetch(`${API_URL}/academy/team?format=csv`, { cache: "no-store" });
    if (!res.ok) throw Object.assign(new Error(`GET /academy/team -> ${res.status}`), { status: res.status });
    return res.blob();
  },
};
