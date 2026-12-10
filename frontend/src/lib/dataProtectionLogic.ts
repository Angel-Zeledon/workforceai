// Data protection, holdings and entry channels: pure helpers of the three settings screens. The server decides who may
// change what and what applies; this only orders, explains and builds text. No imports, so `node --test` runs it.
// Contract: backend/internal/api/{dataguard,holding,channels}.go

export const GUARD_PROVIDERS = ["openai", "anthropic", "deepseek", "gemini", "kimi", "custom"] as const;
export type GuardProvider = (typeof GUARD_PROVIDERS)[number];

/** Only OpenAI's own endpoint can be told per request not to keep what we send; every other provider needs the
 *  company to confirm that its contract with that provider includes zero data retention. */
export function zdrMode(provider: string): "request" | "contract" {
  return provider === "openai" ? "request" : "contract";
}

export interface GuardSettings {
  zero_retention_required: boolean;
  zdr_attested: string[];
  zdr_attested_by?: string;
  zdr_attested_at?: string;
  home_region: string;
  allowed_regions: string[];
  provider_regions: Record<string, string>;
}

export const emptyGuard = (): GuardSettings => ({ zero_retention_required: false, zdr_attested: [], home_region: "", allowed_regions: [], provider_regions: {} });

/** Reads what the server sent; anything odd becomes the empty setting. */
export function readGuard(raw: unknown): GuardSettings {
  const r = (raw ?? {}) as Partial<GuardSettings>;
  const list = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
  const pr: Record<string, string> = {};
  if (r.provider_regions && typeof r.provider_regions === "object") for (const [k, v] of Object.entries(r.provider_regions)) if (typeof v === "string") pr[k] = v;
  return { zero_retention_required: r.zero_retention_required === true, zdr_attested: list(r.zdr_attested), ...(r.zdr_attested_by ? { zdr_attested_by: r.zdr_attested_by } : {}), ...(r.zdr_attested_at ? { zdr_attested_at: r.zdr_attested_at } : {}),
    home_region: typeof r.home_region === "string" ? r.home_region : "", allowed_regions: list(r.allowed_regions), provider_regions: pr };
}

/** Providers that could NOT answer today if zero retention were mandatory: they have no per-request control and the company has
 *  not confirmed a contract for them. The screen lists them so nobody is surprised by a refused call. */
export function zdrBlocked(s: GuardSettings, providers: readonly string[] = GUARD_PROVIDERS): string[] {
  if (!s.zero_retention_required) return [];
  return providers.filter((p) => zdrMode(p) === "contract" && !s.zdr_attested.includes(p));
}

/** Providers that could NOT answer with the regions chosen: the region where they run is unknown or not allowed. */
export function regionBlocked(s: GuardSettings, providers: readonly string[] = GUARD_PROVIDERS): string[] {
  const allowed = new Set([...(s.allowed_regions ?? []), ...(s.home_region ? [s.home_region] : [])]);
  if (allowed.size === 0) return [];
  return providers.filter((p) => { const r = s.provider_regions[p]; return !r || !allowed.has(r); });
}

/** Toggles one value of a list, keeping it sorted and without repeats. */
export function toggleIn(list: readonly string[], v: string): string[] {
  const s = new Set(list);
  if (s.has(v)) s.delete(v); else s.add(v);
  return [...s].sort();
}

/** Sets or clears the region of one provider. */
export function setProviderRegion(map: Record<string, string>, provider: string, region: string): Record<string, string> {
  const out = { ...map };
  if (region) out[provider] = region; else delete out[provider];
  return out;
}

// ---- holding ----

export interface CompanyFigures { org_id: string; name: string; agents: number; month_spend_usd: number; tasks: number; legal_holds: number; zero_retention: boolean; home_region: string; own_key: boolean; external_agents: number; unavailable?: boolean }
export interface HoldingPolicy { zero_retention_required: boolean; data_regions: string[] }

/** Whether a company meets the floor of its holding (the same rule the server counts in the totals). */
export function meetsFloor(c: CompanyFigures, p: HoldingPolicy): boolean {
  return !c.unavailable && (!p.zero_retention_required || c.zero_retention) && (p.data_regions.length === 0 || c.home_region !== "");
}

/** What a company is missing of the floor, for the table ("zdr", "region"). */
export function floorGaps(c: CompanyFigures, p: HoldingPolicy): ("zdr" | "region")[] {
  if (c.unavailable) return [];
  const out: ("zdr" | "region")[] = [];
  if (p.zero_retention_required && !c.zero_retention) out.push("zdr");
  if (p.data_regions.length > 0 && c.home_region === "") out.push("region");
  return out;
}

export const money = (n: number, locale = "es"): string => new Intl.NumberFormat(locale, { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(Number.isFinite(n) ? n : 0);

/** Reads a template file the direction picked: it must be a JSON object. Returns the text to send, or null. */
export function readTemplateFile(text: string): string | null {
  try { const v = JSON.parse(text); return v && typeof v === "object" && !Array.isArray(v) ? JSON.stringify(v) : null; } catch { return null; }
}

// ---- channels ----

export type ChannelKind = "api" | "email" | "widget";
export const CHANNEL_KINDS: ChannelKind[] = ["api", "email", "widget"];

export interface Channel { id: string; kind: ChannelKind; name: string; office_id: string; sponsor_id: string; secret_prefix: string; allowed_origins: string[]; allowed_senders: string[]; daily_limit: number; created_at: string; revoked_at?: string; last_used_at?: string }

/** One origin per line or comma: scheme://host[:port], no path, no wildcard. Returns the clean list or the first wrong line. */
export function parseOrigins(text: string): { ok: string[]; bad?: string } {
  const ok: string[] = [];
  for (const raw of text.split(/[\n,;]+/)) {
    const v = raw.trim().toLowerCase();
    if (!v) continue;
    if (!/^https?:\/\/[a-z0-9.-]+(:\d{1,5})?$/.test(v)) return { ok, bad: raw.trim() };
    if (!ok.includes(v)) ok.push(v);
  }
  return { ok };
}

/** Senders allowed to write to a department address: a@x.com or @x.com, one per line or comma. */
export function parseSenders(text: string): { ok: string[]; bad?: string } {
  const ok: string[] = [];
  for (const raw of text.split(/[\n,;]+/)) {
    const v = raw.trim().toLowerCase();
    if (!v) continue;
    if (!/^[^\s@<>,;]*@[^\s@<>,;]+$/.test(v)) return { ok, bad: raw.trim() };
    if (!ok.includes(v)) ok.push(v);
  }
  return { ok };
}

/** What the person copies after creating a channel. `base` is the public API base (".../api/v1"). */
export function channelSnippet(kind: ChannelKind, base: string, secret: string): string {
  const b = base.replace(/\/+$/, "");
  if (kind === "api") return `curl -X POST ${b}/channel/ask \\\n  -H "Authorization: Bearer ${secret}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"text":"...", "wait":true}'`;
  if (kind === "widget") return `<script src="${b}/channel/widget.js" data-key="${secret}" async></script>`;
  return `${b}/channel/email/${secret}`;
}

export const withoutTrailing = (s: string) => s.replace(/\/+$/, "");
