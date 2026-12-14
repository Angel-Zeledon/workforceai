/**
 * Model routing by organization (Administración › Políticas): pure rules of the screen. Contract:
 * backend/internal/application/modelrouting.go and backend/internal/api/modelpolicy.go. The server decides who may write
 * (the platform administration, TI), validates every value and applies "the organization's value replaces the installation's";
 * this file only prepares what the screen shows and sends.
 */

export type Tier = "small" | "standard" | "large";
export const TIERS: Tier[] = ["small", "standard", "large"];

export interface RoutingValues {
  tiers: Record<string, Record<string, string>>;
  /** null = the installation decides */
  adaptive: boolean | null;
  adaptive_small: number;
  order: string[];
}

export interface InstallValues {
  tiers: Record<string, Record<string, string>>;
  adaptive: boolean;
  adaptive_small: number;
  order: string[];
}

export interface DeptCap {
  office_id: string;
  name: string;
  parent_id: string;
  /** the ceiling set on this department ("" = none) */
  own: "" | Tier;
  /** the strictest of the branch, and the department that sets it */
  effective: "" | Tier;
  from?: string;
}

export interface RoutingView {
  org: RoutingValues;
  install: InstallValues;
  effective: RoutingValues;
  departments: DeptCap[];
  configured_providers: string[];
  default_provider: string;
  can_edit: boolean;
}

/** What the form edits. Models are text by tier and provider; blank = use the installation's (or the provider's normal model). */
export interface RoutingDraft {
  tiers: Record<Tier, Record<string, string>>;
  adaptive: "inherit" | "on" | "off";
  adaptiveSmall: string;
  order: string[];
}

const BRANDS: Record<string, string> = {
  openai: "OpenAI", anthropic: "Anthropic", deepseek: "DeepSeek", gemini: "Gemini", kimi: "Kimi", vllm: "vLLM", ollama: "Ollama",
  lmstudio: "LM Studio", tgi: "Hugging Face TGI", azure_openai: "Azure OpenAI",
};
/** The name of a provider as people know it; "custom" has a translated name (the caller passes it). */
export const providerName = (id: string, custom: string): string => (id === "custom" ? custom : BRANDS[id] ?? id);

export function draftOf(v: RoutingView): RoutingDraft {
  const tiers = { small: {}, standard: {}, large: {} } as RoutingDraft["tiers"];
  for (const t of TIERS) tiers[t] = { ...(v.org.tiers?.[t] ?? {}) };
  return {
    tiers, adaptive: v.org.adaptive === null || v.org.adaptive === undefined ? "inherit" : v.org.adaptive ? "on" : "off",
    adaptiveSmall: v.org.adaptive_small > 0 ? String(v.org.adaptive_small) : "", order: [...(v.org.order ?? [])],
  };
}

/** The body of PUT /settings/model-routing: blank models are dropped (they fall back to the installation's). */
export function toInput(d: RoutingDraft): { tiers: Record<string, Record<string, string>>; adaptive: boolean | null; adaptive_small: number; order: string[] } {
  const tiers: Record<string, Record<string, string>> = {};
  for (const t of TIERS) {
    const m: Record<string, string> = {};
    for (const [p, name] of Object.entries(d.tiers[t] ?? {})) if (name.trim()) m[p] = name.trim();
    if (Object.keys(m).length) tiers[t] = m;
  }
  const n = Number(d.adaptiveSmall);
  return { tiers, adaptive: d.adaptive === "inherit" ? null : d.adaptive === "on", adaptive_small: Number.isFinite(n) && n > 0 ? Math.round(n) : 0, order: [...d.order] };
}

export const isDirty = (a: RoutingDraft, b: RoutingDraft): boolean => JSON.stringify(toInput(a)) !== JSON.stringify(toInput(b));

const MODEL_NAME = /^[A-Za-z0-9][A-Za-z0-9._:\-/]{0,79}$/;

/** Problems the person can fix before saving: i18n key plus the field. The server validates again. */
export function problems(d: RoutingDraft): { field: string; key: string }[] {
  const out: { field: string; key: string }[] = [];
  for (const t of TIERS) {
    for (const [p, name] of Object.entries(d.tiers[t] ?? {})) {
      if (name.trim() && !MODEL_NAME.test(name.trim())) out.push({ field: `${t}.${p}`, key: "mrt.err.model" });
    }
  }
  if (d.adaptiveSmall.trim() !== "") {
    const n = Number(d.adaptiveSmall);
    if (!Number.isInteger(n) || n < 100 || n > 8000) out.push({ field: "adaptiveSmall", key: "mrt.err.tokens" });
  }
  return out;
}

/** Where the model shown for a tier and provider comes from. */
export function modelSource(v: RoutingView, d: RoutingDraft, tier: Tier, provider: string): { value: string; source: "org" | "install" | "none" } {
  const own = (d.tiers[tier]?.[provider] ?? "").trim();
  if (own) return { value: own, source: "org" };
  const inst = v.install.tiers?.[tier]?.[provider];
  return inst ? { value: inst, source: "install" } : { value: "", source: "none" };
}

export function addToOrder(order: string[], provider: string): string[] {
  return order.includes(provider) ? order : [...order, provider];
}
export const removeFromOrder = (order: string[], provider: string): string[] => order.filter((p) => p !== provider);
export function moveInOrder(order: string[], i: number, dir: -1 | 1): string[] {
  const j = i + dir;
  if (i < 0 || j < 0 || i >= order.length || j >= order.length) return order;
  const out = [...order];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

/** Departments in tree order (a department right under its parent) with their depth, for the indented list. */
export function deptRows(depts: DeptCap[]): { d: DeptCap; depth: number }[] {
  const byParent = new Map<string, DeptCap[]>();
  const ids = new Set(depts.map((d) => d.office_id));
  for (const d of depts) {
    const p = ids.has(d.parent_id) ? d.parent_id : "";
    byParent.set(p, [...(byParent.get(p) ?? []), d]);
  }
  const out: { d: DeptCap; depth: number }[] = [];
  const walk = (parent: string, depth: number, seen: Set<string>) => {
    for (const d of byParent.get(parent) ?? []) {
      if (seen.has(d.office_id)) continue;
      out.push({ d, depth });
      walk(d.office_id, depth + 1, new Set([...seen, d.office_id]));
    }
  };
  walk("", 0, new Set());
  return out;
}

/** How a department's ceiling reads: its own, one inherited from a department above, or none. */
export function capState(d: DeptCap): "own" | "inherited" | "none" {
  if (!d.effective) return "none";
  return d.from && d.from !== d.office_id ? "inherited" : "own";
}

/** A department cannot be looser than the branch above: which tiers a select should offer ("" always, to go back to inherit). */
export function capChoices(): ("" | Tier)[] { return ["", ...TIERS]; }
