/** The eight groups of the agent's sheet "Configurar agente" (`/agents/<id>?tab=`), one question each. Old tab names (the
 *  four of before: who, where, skills, perms) and their aliases land in the right group. Pure: tests in agentSheetLogic.test.mjs. */
export const SHEET_TABS = ["identity", "where", "knows", "decides", "intake", "responsible", "history", "lifecycle"] as const;
export type SheetTab = (typeof SHEET_TABS)[number];

const ALIAS: Record<string, SheetTab> = {
  // the previous four tabs
  who: "identity", profile: "identity", quien: "identity", perfil: "identity", identidad: "identity",
  office: "where", offices: "where", oficina: "where", position: "where", puesto: "where", access: "where",
  skills: "knows", skill: "knows", habilidades: "knows", sabe: "knows", folders: "knows", carpetas: "knows", conexiones: "knows", connections: "knows",
  perms: "decides", permissions: "decides", permission: "decides", permisos: "decides", can: "decides", budget: "decides", gasto: "decides", tope: "decides",
  ficha: "intake", intake: "intake", riesgo: "intake", risk: "intake",
  responsable: "responsible", owner: "responsible",
  historial: "history", versions: "history", versiones: "history",
  pause: "lifecycle", pausa: "lifecycle", ciclo: "lifecycle",
};

export function resolveSheetTab(raw: string | null | undefined): SheetTab {
  const k = String(raw ?? "").trim().toLowerCase();
  if ((SHEET_TABS as readonly string[]).includes(k)) return k as SheetTab;
  return ALIAS[k] ?? "identity";
}

/** Where a setting comes from, from the most general to the most concrete (the most specific value wins). */
export type ConfigSource = "empresa" | "departamento" | "puesto" | "especialidad" | "agente";

/** The settings of the endpoint GET /agents/{id}/config that each group shows (the group edits through its own sections). */
export const GROUP_SETTINGS: Record<SheetTab, readonly string[]> = {
  identity: ["instructions", "tone", "creativity"],
  where: ["position", "offices"],
  knows: ["skills", "folders", "connections"],
  decides: ["autonomy_level", "autonomy_ceiling", "permission_exceptions", "spend_cap", "house_rules"],
  intake: [],
  responsible: ["responsible"],
  history: [],
  lifecycle: [],
};

export interface OriginInput { source: string; source_name?: string; inherited: boolean; editable_by_you: boolean; lower_only?: boolean }

export interface Origin {
  /** "own": the agent has a value of its own; "inherited": it follows its origin; "fixed": inherited and not changeable by this person. */
  kind: "own" | "inherited";
  /** i18n key of the origin ("la empresa", "el departamento {name}"...) and its params. */
  sourceKey: string;
  sourceParams: { name?: string };
  canChange: boolean;
  lowerOnly: boolean;
}

const NAMED: ReadonlySet<string> = new Set(["departamento", "puesto", "especialidad"]);

/** What the label of a setting says: «Heredado de {origen} · Cambiar solo para este agente» or «Propio de este agente». */
export function originOf(s: OriginInput): Origin {
  const src = (["empresa", "departamento", "puesto", "especialidad", "agente"] as string[]).includes(s.source) ? s.source : "empresa";
  const name = (s.source_name ?? "").trim();
  const sourceKey = NAMED.has(src) ? (name ? `agentcfg.src.${src}` : `agentcfg.src.${src}.plain`) : `agentcfg.src.${src}`;
  return { kind: s.inherited ? "inherited" : "own", sourceKey, sourceParams: name ? { name } : {}, canChange: s.editable_by_you, lowerOnly: !!s.lower_only && s.editable_by_you };
}

/** The spend cap may only go down for a person who cannot raise it: from no cap any amount lowers it. */
export function spendCapAllowed(current: number, next: number, lowerOnly: boolean): { ok: boolean; reason?: "invalid" | "raise" } {
  if (!Number.isFinite(next) || next < 0 || next > 1_000_000) return { ok: false, reason: "invalid" };
  if (lowerOnly && current > 0 && (next === 0 || next > current)) return { ok: false, reason: "raise" };
  return { ok: true };
}

/** Parses what was typed in the cap box ("25", "25,5"); empty = 0 (no cap of its own). */
export function parseCapInput(raw: string): number {
  const v = raw.trim().replace(",", ".");
  if (v === "") return 0;
  return /^\d+(\.\d{1,2})?$/.test(v) ? Number(v) : NaN;
}
