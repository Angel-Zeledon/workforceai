// Pure logic of the training center: order of units, previous/next, progress, stable shuffle, practice grading,
// certificate codes and the exam clock. No React, no network (tested in logic.test.mjs).
import type { Cambio, CertState, ExamQuestion, FlatUnit, Pregunta, Ruta, TeamRow, TrainingState } from "./types";

export const unitKey = (ruta: string, modulo: string, unidad: string) => `${ruta}/${modulo}/${unidad}`;

/** Every unit of the route in reading order. */
export function flattenUnits(r: Ruta): FlatUnit[] {
  const out: FlatUnit[] = [];
  r.modulos.forEach((m, mi) => m.unidades.forEach((u) => out.push({ key: unitKey(r.id, m.id, u.id), modulo: m, unidad: u, moduleIndex: mi, index: out.length })));
  return out;
}

export interface Neighbors {
  /** 1-based position inside the module and the module's unit count ("Unidad n de m") */
  n: number; m: number;
  prev: { modulo: string; unidad: string } | null;
  next: { modulo: string; unidad: string } | null;
  /** the last unit of its module: the practice check comes after it */
  lastOfModule: boolean;
  lastOfRoute: boolean;
}

/** Where a unit sits and where the arrows lead (across modules too). null when it does not exist. */
export function neighbors(r: Ruta, modulo: string, unidad: string): Neighbors | null {
  const flat = flattenUnits(r);
  const i = flat.findIndex((f) => f.modulo.id === modulo && f.unidad.id === unidad);
  if (i < 0) return null;
  const at = (j: number) => (j >= 0 && j < flat.length ? { modulo: flat[j].modulo.id, unidad: flat[j].unidad.id } : null);
  const mod = flat[i].modulo;
  const lastOfModule = mod.unidades[mod.unidades.length - 1].id === unidad;
  return { n: mod.unidades.findIndex((u) => u.id === unidad) + 1, m: mod.unidades.length, prev: at(i - 1), next: at(i + 1), lastOfModule, lastOfRoute: i === flat.length - 1 };
}

export interface Progress { done: number; total: number; pct: number; minutesLeft: number; minutesTotal: number }

export function routeProgress(r: Ruta, done: ReadonlySet<string>): Progress {
  const flat = flattenUnits(r);
  const d = flat.filter((f) => done.has(f.key));
  const minutesTotal = flat.reduce((s, f) => s + f.unidad.minutos, 0);
  const minutesLeft = flat.filter((f) => !done.has(f.key)).reduce((s, f) => s + f.unidad.minutos, 0);
  return { done: d.length, total: flat.length, pct: flat.length ? Math.round((d.length / flat.length) * 100) : 0, minutesLeft, minutesTotal };
}

export function moduleProgress(r: Ruta, moduloId: string, done: ReadonlySet<string>): { done: number; total: number } {
  const m = r.modulos.find((x) => x.id === moduloId);
  if (!m) return { done: 0, total: 0 };
  return { done: m.unidades.filter((u) => done.has(unitKey(r.id, m.id, u.id))).length, total: m.unidades.length };
}

/** The unit to continue with: the first one not done (null when everything is done or the route is empty). */
export function resumeUnit(r: Ruta, done: ReadonlySet<string>): FlatUnit | null {
  return flattenUnits(r).find((f) => !done.has(f.key)) ?? null;
}

/** Progress of the server and of this device together (marking is never lost when one side is offline). */
export function mergeProgress(local: Iterable<string>, server: Iterable<string>): Set<string> {
  return new Set([...local, ...server]);
}

// --- practice check ---

/** A stable shuffle of n positions for (key, question): same on the server render and in every browser. */
export function shuffleOrder(key: string, qi: number, n: number): number[] {
  let h = 2166136261;
  for (const ch of `${key}:${qi}`) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
  const order = Array.from({ length: n }, (_, i) => i);
  for (let i = n - 1; i > 0; i--) {
    h = Math.imul(h ^ (h >>> 15), 2246822519) >>> 0;
    const j = h % (i + 1);
    [order[i], order[j]] = [order[j], order[i]];
  }
  return order;
}

export interface ShownOption { text: string; /** index in the data; 0 is the right one */ orig: number }
export const shownOptions = (key: string, qi: number, q: Pregunta): ShownOption[] =>
  shuffleOrder(key, qi, q.options.length).map((orig) => ({ text: q.options[orig], orig }));

/** The option that was picked (by its index in the data) is right when it is the first one. */
export const isRight = (orig: number | null) => orig === 0;

export const PASS_SHARE = 0.8;
export const neededToPass = (total: number) => Math.ceil(total * PASS_SHARE - 1e-9);

export interface PracticeScore { right: number; total: number; passed: boolean; missed: number[] }
export function scorePractice(picks: (number | null)[]): PracticeScore {
  const right = picks.filter(isRight).length;
  return { right, total: picks.length, passed: right >= neededToPass(picks.length), missed: picks.map((p, i) => (isRight(p) ? -1 : i)).filter((i) => i >= 0) };
}

// --- certificates ---

const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
/** Reads what a person typed or pasted as a certificate code: "wfa ab12 cd34", "WFA-AB12-CD34"... (Crockford base32 forgives O, I and L). */
export function normalizeCode(raw: string): string {
  const s = raw.toUpperCase().replace(/[^A-Z0-9]/g, "");
  const body = (s.startsWith("WFA") ? s.slice(3) : s).replace(/O/g, "0").replace(/[IL]/g, "1");
  if (body.length !== 8 || [...body].some((c) => !CROCKFORD.includes(c))) return "";
  return `WFA-${body.slice(0, 4)}-${body.slice(4)}`;
}
export const isValidCode = (raw: string) => normalizeCode(raw) !== "";

// --- exam ---

/** Milliseconds left on the server's clock: `offsetMs` is (server now - this device's now), taken from a response. */
export function remainingMs(endsAt: string, nowMs: number, offsetMs: number): number {
  const end = Date.parse(endsAt);
  return Number.isNaN(end) ? 0 : Math.max(0, end - (nowMs + offsetMs));
}
export function clockOffset(serverDateHeader: string | null | undefined, nowMs: number): number {
  const s = serverDateHeader ? Date.parse(serverDateHeader) : NaN;
  return Number.isNaN(s) ? 0 : s - nowMs;
}
export function fmtClock(ms: number): string {
  const total = Math.ceil(ms / 1000);
  const m = Math.floor(total / 60), s = total % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export const answeredCount = (answers: (number | null)[]) => answers.filter((a) => a !== null && a !== undefined).length;

/** Answers saved in the server and in this browser: the server wins where it has one, the browser fills the gaps. */
export function mergeAnswers(server: (number | null)[], local: (number | null)[] | null | undefined, questions: ExamQuestion[]): (number | null)[] {
  return questions.map((q, i) => {
    const s = server[i] ?? null;
    if (s !== null) return s;
    const l = local?.[i] ?? null;
    return l !== null && Number.isInteger(l) && l >= 0 && l < q.options.length ? l : null;
  });
}

/** Can the person start now, or when: from the state of the certification. */
export function examGate(c: CertState | undefined, nowMs: number): { kind: "start" | "resume" | "passed" | "wait"; until?: string } {
  if (!c || c.status === "none") return { kind: "start" };
  if (c.status === "open") return { kind: "resume" };
  if (c.status === "passed") return { kind: "passed" };
  if (c.retry_at && Date.parse(c.retry_at) > nowMs) return { kind: "wait", until: c.retry_at };
  return { kind: "start" };
}

// --- training (employee route: completion record instead of an exam) ---

/** The version of the module as the content declares it (1 when it says nothing). */
export const rutaVersion = (r: Ruta) => (Number.isInteger(r.version) && (r.version as number) >= 1 ? (r.version as number) : 1);

/** The route ends in an exam certification (leader, direction) rather than in a completion record. */
export const hasExam = (r: Ruta) => !r.constancia && !!r.certificacion;

/** What changed after the version a person completed, oldest first: the only thing they have to read again. */
export function pendingChanges(r: Ruta, reviewFrom: number): Cambio[] {
  const cur = rutaVersion(r);
  return (r.cambios ?? []).filter((c) => c.version > reviewFrom && c.version <= cur).sort((a, b) => a.version - b.version);
}

export const allUnitsDone = (r: Ruta, done: ReadonlySet<string>) => flattenUnits(r).every((f) => done.has(f.key));

export type TrainingStep = "completed" | "review" | "finish" | "study";

/** What the person sees next: the record (completed), the changes to review, the button to finish, or the units left. */
export function trainingStep(r: Ruta, done: ReadonlySet<string>, t: TrainingState | undefined): TrainingStep {
  if (t?.status === "completed") return "completed";
  if (t?.status === "review") return "review";
  return allUnitsDone(r, done) ? "finish" : "study";
}

export interface TrainingCounts { completed: number; review: number; none: number }
/** Mi equipo: how many people have the current version, how many have to review changes and how many never completed it. */
export function trainingCounts(rows: Pick<TeamRow, "training">[]): TrainingCounts {
  const c: TrainingCounts = { completed: 0, review: 0, none: 0 };
  for (const r of rows) c[r.training?.status ?? "none"]++;
  return c;
}
