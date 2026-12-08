// Types of the training center (docs/superpowers/specs/2026-12-06-capacitacion-y-certificaciones-design.md).

export type RutaId = "empleado" | "lider" | "direccion";
export const RUTA_IDS: RutaId[] = ["empleado", "lider", "direccion"];
export type Nivel = "fundamentos" | "asociado" | "experto";

export type Bloque =
  | { tipo: "texto"; texto: string }
  | { tipo: "pasos"; items: string[] }
  | { tipo: "nota"; texto: string };

/** A practice question: the first option is the right one in the data (the screen shuffles them). */
export interface Pregunta { q: string; options: string[]; why: string }

export interface Unidad {
  id: string; titulo: string; minutos: number; tipo: "app" | "concepto";
  aprenderas: string[]; bloques: Bloque[];
  en_la_app?: { ruta: string; pasos: string[] };
  errores?: string[];
}
export interface Modulo { id: string; titulo: string; descripcion: string; unidades: Unidad[]; practica: Pregunta[] }
/** A material change of the training module: what a person who studied an older version only has to read. */
export interface Cambio { version: number; fecha?: string; resumen: string; unidades?: string[] }
export interface Ruta {
  id: RutaId; nivel: Nivel; horas: number; titulo: string; resumen: string; para_quien: string; objetivos: string[];
  /** the leader and direction routes end in an exam certification */
  certificacion?: { id: string; titulo: string };
  /** the employee route is a short training that ends in a completion record (constancia de formación), no exam */
  constancia?: { titulo: string };
  /** version of the module (1 when missing) and what changed in each one; people review only the changes */
  version?: number;
  cambios?: Cambio[];
  modulos: Modulo[];
}

/** One unit in reading order, with where it sits. */
export interface FlatUnit { key: string; modulo: Modulo; unidad: Unidad; moduleIndex: number; index: number }

// --- API (server) ---
export type CertStatus = "none" | "open" | "passed" | "failed";
export interface CertState { cert: string; status: CertStatus; code?: string; issued_at?: string; best?: number; retry_at?: string; exam_id?: string }
export type TrainingStatus = "none" | "completed" | "review";
export interface TrainingState { module: string; version: number; minutes?: number; status: TrainingStatus; completed_at?: string; review_from?: number }
export interface AcademyMe { progress: string[]; certs: CertState[]; training?: TrainingState }
export interface CertInfo { id: string; title: string; level: string; questions: number; minutes: number; pass: number; available?: boolean; retired?: boolean }
export interface PublicCertificate { code: string; full_name: string; cert: string; title: string; level: string; issued_at: string; valid: boolean }
export interface ExamQuestion { q: string; options: string[] }
export interface Exam { id: string; cert: string; ends_at: string; questions: ExamQuestion[]; answers: (number | null)[] }
export interface ModuleResult { module: string; right: number; total: number }
export interface ExamResult { score: number; total: number; pass: number; passed: boolean; by_module: ModuleResult[]; code?: string; retry_at?: string }
export interface TeamRow {
  user_id: string; name: string; email: string; offices: string[];
  progress: Record<string, number>; certs: { cert: string; issued_at: string; code: string }[]; last_attempt?: string;
  training?: { status: TrainingStatus; version: number; completed_at?: string };
}
