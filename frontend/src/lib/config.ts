// En producción (detrás de Caddy, mismo dominio) no se define ninguna variable:
// la API es relativa (/api/v1) y el WebSocket se deriva de window.location.
// En dev, docker-compose.yml / .env.local pueden sobrescribirlas con NEXT_PUBLIC_*.
const envApi = process.env.NEXT_PUBLIC_API_URL;
const envWs = process.env.NEXT_PUBLIC_WS_URL;

function deriveWsUrl(): string {
  if (typeof window === "undefined") return "/ws"; // SSR/build: no se usa, solo el navegador abre el socket
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws`;
}

export const API_URL = (envApi || "/api/v1").replace(/\/$/, "");
export const WS_URL = envWs || deriveWsUrl();
export const MOCK = process.env.NEXT_PUBLIC_MOCK === "true";
/**
 * Public sites of the mymlflow family, configurable at build time (NEXT_PUBLIC_*). On-premise images are built with
 * NEXT_PUBLIC_LANDING_URL= (empty): that switches every link to our sites off (logo to the app itself, no docs, learning or
 * app-switch entries), because nothing in the product may depend on our servers.
 */
const own = process.env.NEXT_PUBLIC_LANDING_URL; // unset or "auto": the default sites; "": none; anything else: that landing
const offline = own === "";
const clean = (v: string | undefined, dflt: string) => (v ?? (offline ? "" : dflt)).replace(/\/$/, "");
/** mymlflow.com: landing and documentation of mymlflow Office live there (https://mymlflow.com/office, /docs/office). */
export const SITE_URL = clean(process.env.NEXT_PUBLIC_SITE_URL, "https://mymlflow.com");
/** learning.mymlflow.com: lessons per profession (https://learning.mymlflow.com/office). */
export const LEARNING_URL = clean(process.env.NEXT_PUBLIC_LEARNING_URL, "https://learning.mymlflow.com");
/** app.mymlflow.com: the portal where a person picks mymlflow Office or mymlflow Labs. */
export const APP_PORTAL_URL = clean(process.env.NEXT_PUBLIC_APP_PORTAL_URL, "https://app.mymlflow.com");

/** Spanish has its own path (/es/...); English is the default of the site and Portuguese reads the English one. */
const prefix = (locale: string) => (locale === "es" ? "/es" : "");
/** The mymlflow Office landing (the logo on the sign-in screens, the old /welcome link). "/" when the sites are off. */
export function landingUrl(locale = "es"): string {
  if (own === "") return "/";
  if (own && own !== "auto") return own.replace(/\/$/, "");
  return SITE_URL ? `${SITE_URL}${prefix(locale)}/office` : "/";
}
/** A page of the mymlflow Office documentation (empty path = the index). Empty when the sites are off. */
export function docsUrl(locale = "es", path = ""): string { return SITE_URL ? `${SITE_URL}${prefix(locale)}/docs/office${path ? `/${path}` : ""}` : ""; }
/**
 * Own legal pages of the company (on-premise: the customer is the data controller, not us). NEXT_PUBLIC_LEGAL_URL=https://intranet/legal
 * makes every legal link point to `<that>/<page>` (terms, privacy...). It wins over our own pages in any mode.
 */
export const LEGAL_URL = (process.env.NEXT_PUBLIC_LEGAL_URL ?? "").replace(/\/$/, "");
/** The pages of the single legal set of mymlflow (slugs in English; Spanish under /es, Portuguese reads the English one). */
/** Version of the terms and privacy notice shown at sign-up; the server keeps it as proof (backend auth.LegalVersion; a test keeps both equal). */
export const LEGAL_VERSION = "2026-12-14";
export type LegalPage = "terms" | "privacy" | "cookies" | "imprint" | "dpa" | "ai";
export const LEGAL_PAGES: LegalPage[] = ["terms", "privacy", "cookies", "imprint", "dpa", "ai"];
/**
 * A legal page. Hosted (our sites on): https://mymlflow.com/legal/<page>, https://mymlflow.com/es/legal/<page>.
 * On-premise (sites off): the company's own page from NEXT_PUBLIC_LEGAL_URL, or "" (the link is not shown).
 */
export function legalUrl(locale = "es", page: LegalPage = "terms"): string {
  if (LEGAL_URL) return `${LEGAL_URL}/${page}`;
  return SITE_URL ? `${SITE_URL}${prefix(locale)}/legal/${page}` : "";
}
/** The lessons of mymlflow Office on learning.mymlflow.com. Empty when the sites are off. */
export function learningUrl(locale = "es"): string { return LEARNING_URL ? `${LEARNING_URL}${prefix(locale)}/office` : ""; }
/**
 * The user guide of mymlflow Office became courses on learning.mymlflow.com: each guide page (English slug, as in
 * GUIDE_EN of conceptRegistry) is one step. Map kept in step with apps/learn/content/tracks-coverage.md (Office).
 */
export const GUIDE_STEP: Record<string, string> = {
  "getting-started": "office-getting-started/start/getting-started",
  "first-week": "office-getting-started/start/first-week",
  "your-chat": "office-getting-started/daily-work/your-chat",
  "the-office": "office-getting-started/daily-work/the-office",
  "files-and-chats": "office-getting-started/daily-work/files-and-chats",
  "projects": "office-getting-started/daily-work/projects",
  "approvals": "office-getting-started/daily-work/approvals",
  "work-where-you-are": "office-getting-started/anywhere/work-where-you-are",
  "field-view": "office-getting-started/anywhere/field-view",
  "shop-and-coins": "office-getting-started/anywhere/shop-and-coins",
  "my-department": "office-department-leaders/department/my-department",
  "departments": "office-department-leaders/department/departments",
  "practice-mode": "office-department-leaders/department/practice-mode",
  "my-template": "office-department-leaders/department/my-template",
  "create-an-agent": "office-department-leaders/agents/create-an-agent",
  "skills": "office-department-leaders/agents/skills",
  "capabilities": "office-department-leaders/agents/capabilities",
  "agent-traces": "office-department-leaders/agents/agent-traces",
  "company-view": "office-management/company/company-view",
  "settings": "office-management/company/settings",
  "approvals-and-security": "office-management/control/approvals-and-security",
};
/** The learning step of a guide page (English slug). Empty when the sites are off or the page is unknown. */
export function guideUrl(locale = "es", enSlug = ""): string {
  const step = GUIDE_STEP[enSlug];
  return LEARNING_URL && step ? `${LEARNING_URL}${prefix(locale)}/courses/${step}/` : "";
}
/** The trust center of mymlflow Office (security overview page of its documentation). */
export function trustUrl(locale = "es"): string { return docsUrl(locale, "trust/security-overview"); }
/** "Switch app": back to the portal, asking to choose again. Empty when there is no portal (on-premise). */
export const SWITCH_APP_URL = APP_PORTAL_URL ? `${APP_PORTAL_URL}/?choose=1` : "";
/** For the screens that only need "the landing" (Spanish, the product's default language). */
export const LANDING_URL = landingUrl("es");
