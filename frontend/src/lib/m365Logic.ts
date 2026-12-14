/** Microsoft 365 card of Ajustes (Teams bot and Office add-ins). Contract: backend/internal/api/m365.go. Pure logic, no React. */

export interface M365View {
  bot_configured: boolean; bot_app_id?: string; addin_configured: boolean; addin_client_id?: string;
  messages_url: string; app_url: string;
  bound: boolean; verified: boolean; verified_by?: string; verified_at?: string; proof_available: boolean; tenant_id: string; enabled: boolean; offices: string[]; locale: "es" | "en" | "pt"; high_risk_in_app: boolean;
  updated_by?: string; updated_at?: string; accounts_available: boolean;
}

export interface M365Input { tenant_id?: string; enabled?: boolean; offices?: string[]; locale?: "es" | "en" | "pt"; high_risk_in_app?: boolean }

const GUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The directory (tenant) id of Microsoft Entra is a GUID. */
export function isTenantId(s: string): boolean { return GUID.test(s.trim()); }

export function normalizeTenant(s: string): string { return s.trim().toLowerCase(); }

export type StepState = "ok" | "todo";
export interface Step { id: "bot" | "addin" | "tenant"; state: StepState; /** done by whoever runs the platform, not by the company's administrator */ owner: boolean }

/** The three things that have to be true for Microsoft 365 to work, and who does each one. */
export function setupSteps(v: M365View): Step[] {
  return [
    { id: "bot", state: v.bot_configured ? "ok" : "todo", owner: true },
    { id: "addin", state: v.addin_configured ? "ok" : "todo", owner: true },
    { id: "tenant", state: v.bound && v.verified && v.enabled ? "ok" : "todo", owner: false },
  ];
}

/** Whether the packages can be downloaded: the directory is bound (the manifests are made for the organization). */
export function canDownload(v: M365View): boolean { return v.bound && v.verified; }

/** The claim exists but no Microsoft administrator has proved it: Teams and the add-ins refuse the tenant until then. */
export function needsProof(v: M365View): boolean { return v.bound && !v.verified; }

/** Result the callback of the proof sends the browser back with -> i18n key (never the raw value). */
export function proofResultKey(r: string | null): string | null {
  switch (r) {
    case "ok": return "m365.proof.ok";
    case "not_admin": return "m365.proof.notAdmin";
    case "wrong_tenant": return "m365.proof.wrongTenant";
    case "taken": return "m365.err.taken";
    case "expired": return "m365.proof.expired";
    case null: return null;
    default: return "m365.proof.failed";
  }
}

/** Departments selected as the form keeps them: [] = all. Unknown ids (a department that was deleted) are dropped. */
export function cleanOffices(selected: string[], known: string[]): string[] {
  const k = new Set(known);
  return [...new Set(selected)].filter((x) => k.has(x)).sort();
}

export function toggleOffice(selected: string[], id: string): string[] {
  return selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id];
}

/** What changed against the saved view (only what changed is sent). */
export function diffInput(v: M365View | null, f: { tenant: string; enabled: boolean; allOffices: boolean; offices: string[]; locale: M365View["locale"]; highRisk: boolean }): M365Input {
  const out: M365Input = {};
  const t = normalizeTenant(f.tenant);
  if (!v || !v.bound || t !== v.tenant_id) out.tenant_id = t;
  if (!v || f.enabled !== v.enabled) out.enabled = f.enabled;
  const offs = f.allOffices ? [] : [...f.offices].sort();
  if (!v || offs.join(",") !== [...v.offices].sort().join(",")) out.offices = offs;
  if (!v || f.locale !== v.locale) out.locale = f.locale;
  if (!v || f.highRisk !== v.high_risk_in_app) out.high_risk_in_app = f.highRisk;
  return out;
}

/** Error code of the API -> i18n key of the message to show (never the raw text). */
export function m365ErrorKey(status: number, code?: string): string {
  if (code === "m365_tenant_taken" || status === 409) return "m365.err.taken";
  if (status === 400) return "m365.err.tenant";
  return "m365.err.save";
}
