// Simulated /academy for the demo (mock) mode. State lives in this browser (localStorage), so reloads keep it.
import { loadRuta } from "./content";
import { allUnitsDone, neededToPass, rutaVersion } from "./logic";
import type { AcademyMe, CertInfo, CertState, Exam, ExamResult, PublicCertificate, TeamRow, TrainingState } from "./types";

interface MockExam { id: string; cert: string; ends_at: string; items: { q: string; options: string[]; module: string; right: number }[]; answers: (number | null)[]; submitted: boolean }
interface MockState { progress: string[]; exams: MockExam[]; certs: Record<string, { code: string; issued_at: string; best: number }>; failed: Record<string, { best: number; retry_at: string }>; training?: { version: number; completed_at: string } }

const KEY = "wf.learn.mock.v1";
const read = (): MockState => { try { return { progress: [], exams: [], certs: {}, failed: {}, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { progress: [], exams: [], certs: {}, failed: {}, }; } };
const write = (s: MockState) => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private mode */ } };
const TITLES: Record<string, [string, string]> = { empleado: ["Usuario certificado de mymlflow Oficinas", "fundamentos"], lider: ["Líder de departamento certificado", "asociado"], direccion: ["Administrador certificado de mymlflow Oficinas", "experto"] };
const wait = (ms = 120) => new Promise((r) => setTimeout(r, ms));
const rnd = () => { const a = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"; let s = ""; for (let i = 0; i < 8; i++) s += a[Math.floor(Math.random() * a.length)]; return `WFA-${s.slice(0, 4)}-${s.slice(4)}`; };
const err = (status: number, extra: object = {}) => Object.assign(new Error(`mock -> ${status}`), { status }, extra);

async function training(s: MockState): Promise<TrainingState> {
  const ruta = await loadRuta("empleado");
  const version = ruta ? rutaVersion(ruta) : 1;
  const t = s.training;
  if (!t) return { module: "empleado", version, status: "none" };
  return t.version >= version ? { module: "empleado", version, status: "completed", completed_at: t.completed_at } : { module: "empleado", version, status: "review", review_from: t.version };
}

function me(s: MockState, tr: TrainingState): AcademyMe {
  const certs: CertState[] = Object.keys(TITLES).map((cert) => {
    const open = s.exams.find((e) => e.cert === cert && !e.submitted);
    if (s.certs[cert]) return { cert, status: "passed", code: s.certs[cert].code, issued_at: s.certs[cert].issued_at, best: s.certs[cert].best };
    if (open) return { cert, status: "open", exam_id: open.id };
    const f = s.failed[cert];
    return f ? { cert, status: "failed", best: f.best, retry_at: f.retry_at } : { cert, status: "none" };
  });
  return { progress: s.progress, certs, training: tr };
}

export const academyMock = {
  async certifications(): Promise<CertInfo[]> { await wait(); return Object.entries(TITLES).map(([id, [title, level]]) => ({ id, title, level, questions: 30, minutes: 60, pass: 24, available: id !== "empleado", retired: id === "empleado" || undefined })); },
  async certificate(code: string): Promise<PublicCertificate | null> {
    await wait();
    const s = read();
    for (const [cert, c] of Object.entries(s.certs)) if (c.code === code) return { code, full_name: "Persona de ejemplo", cert, title: TITLES[cert][0], level: TITLES[cert][1], issued_at: c.issued_at, valid: true };
    // a fixed example so /verificar can be tried in the demo
    if (code === "WFA-2345-6789") return { code, full_name: "Persona de ejemplo", cert: "empleado", title: TITLES.empleado[0], level: "fundamentos", issued_at: "2026-12-01T10:00:00Z", valid: true };
    return null;
  },
  async me(): Promise<AcademyMe> { await wait(); const s = read(); return me(s, await training(s)); },
  async setProgress(unit: string, done: boolean): Promise<void> { const s = read(); s.progress = done ? [...new Set([...s.progress, unit])] : s.progress.filter((u) => u !== unit); write(s); },
  async completeTraining(): Promise<TrainingState> {
    await wait();
    const s = read();
    const cur = await training(s);
    if (cur.status === "completed") return cur;
    const ruta = await loadRuta("empleado");
    if (cur.status === "none" && ruta && !allUnitsDone(ruta, new Set(s.progress))) throw err(409, { code: "training_incomplete" });
    s.training = { version: cur.version, completed_at: new Date().toISOString() };
    write(s);
    return training(s);
  },
  async startExam(cert: string): Promise<Exam> {
    await wait();
    if (cert === "empleado") throw err(409);
    const s = read();
    if (s.certs[cert]) throw err(409);
    const f = s.failed[cert];
    if (f && Date.parse(f.retry_at) > Date.now()) throw err(429, { retry_at: f.retry_at });
    let ex = s.exams.find((e) => e.cert === cert && !e.submitted);
    if (!ex) {
      const ruta = await loadRuta(cert);
      const pool = (ruta?.modulos ?? []).flatMap((m) => m.practica.map((p) => ({ ...p, module: m.id })));
      if (!pool.length) throw err(404);
      const items = pool.slice(0, 30).map((p, i) => { const order = p.options.map((_, k) => k); order.sort((a, b) => ((a * 7 + i * 3) % 5) - ((b * 7 + i * 3) % 5)); return { q: p.q, module: p.module, options: order.map((k) => p.options[k]), right: order.indexOf(0) }; });
      ex = { id: `mock-${Date.now()}`, cert, ends_at: new Date(Date.now() + 60 * 60_000).toISOString(), items, answers: items.map(() => null), submitted: false };
      s.exams.push(ex); write(s);
    }
    return { id: ex.id, cert, ends_at: ex.ends_at, questions: ex.items.map((i) => ({ q: i.q, options: i.options })), answers: ex.answers };
  },
  async saveAnswers(id: string, answers: (number | null)[]): Promise<void> { const s = read(); const e = s.exams.find((x) => x.id === id); if (e) { e.answers = answers; write(s); } },
  async submit(id: string, answers: (number | null)[]): Promise<ExamResult> {
    await wait(300);
    const s = read();
    const e = s.exams.find((x) => x.id === id);
    if (!e) throw err(404);
    e.answers = answers; e.submitted = true;
    const mods = new Map<string, { right: number; total: number }>();
    let score = 0;
    e.items.forEach((it, i) => { const m = mods.get(it.module) ?? { right: 0, total: 0 }; m.total++; if (answers[i] === it.right) { m.right++; score++; } mods.set(it.module, m); });
    const total = e.items.length, pass = neededToPass(total), passed = score >= pass;
    const res: ExamResult = { score, total, pass, passed, by_module: [...mods].map(([module, v]) => ({ module, ...v })) };
    if (passed) { const code = rnd(); s.certs[e.cert] = { code, issued_at: new Date().toISOString(), best: score }; res.code = code; delete s.failed[e.cert]; }
    else { const retry_at = new Date(Date.now() + 24 * 3600_000).toISOString(); s.failed[e.cert] = { best: score, retry_at }; res.retry_at = retry_at; }
    write(s);
    return res;
  },
  async team(): Promise<TeamRow[]> {
    await wait();
    const c = read().certs;
    return [
      { user_id: "u1", name: "Ana Torres", email: "ana@empresa.example", offices: ["Ventas"], progress: { empleado: 12, lider: 4, direccion: 0 }, certs: [{ cert: "empleado", issued_at: "2026-11-30T09:00:00Z", code: "WFA-AAAA-1111" }], last_attempt: "2026-11-30T09:00:00Z", training: { status: "completed", version: 1, completed_at: "2026-12-01T09:00:00Z" } },
      { user_id: "u2", name: "Luis Pérez", email: "luis@empresa.example", offices: ["Contabilidad"], progress: { empleado: 5, lider: 0, direccion: 0 }, certs: [], last_attempt: "2026-12-02T16:20:00Z", training: { status: "none", version: 0 } },
      { user_id: "u3", name: "Tú (demo)", email: "tu@empresa.example", offices: ["Central"], progress: { empleado: read().progress.length, lider: 0, direccion: 0 }, certs: Object.entries(c).map(([cert, v]) => ({ cert, issued_at: v.issued_at, code: v.code })), training: read().training ? { status: "completed", version: read().training!.version, completed_at: read().training!.completed_at } : { status: "none", version: 0 } },
    ];
  },
  async trainingCsv(): Promise<Blob> {
    const rows = await this.team();
    const cell = (v: string | number) => `"${String(v).replace(/"/g, '""')}"`;
    const state = { completed: "Formación completada", review: "Falta revisar los cambios", none: "Sin completar" };
    const lines = [["Departamento", "Nombre", "Correo", "Módulo", "Versión vigente", "Estado", "Versión completada", "Fecha de la constancia"].map(cell).join(",")];
    for (const r of rows) for (const o of r.offices.length ? r.offices : ["General"]) lines.push([o, r.name, r.email, "empleado", 1, state[r.training?.status ?? "none"], r.training?.version || "", (r.training?.completed_at ?? "").slice(0, 10)].map(cell).join(","));
    return new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
  },
  async teamCsv(): Promise<Blob> {
    const rows = await this.team();
    const cell = (v: string | number) => `"${String(v).replace(/"/g, '""')}"`;
    const lines = [["Nombre", "Correo", "Departamentos", "Empleado", "Líder", "Dirección", "Certificaciones", "Último intento"].map(cell).join(",")];
    for (const r of rows) lines.push([r.name, r.email, r.offices.join(" / "), r.progress.empleado ?? 0, r.progress.lider ?? 0, r.progress.direccion ?? 0, r.certs.map((c) => c.cert).join(" / "), r.last_attempt ?? ""].map(cell).join(","));
    return new Blob(["﻿" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
  },
};
