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
/** The lessons of mymlflow Office on learning.mymlflow.com. Empty when the sites are off. */
export function learningUrl(locale = "es"): string { return LEARNING_URL ? `${LEARNING_URL}${prefix(locale)}/office` : ""; }
/** "Switch app": back to the portal, asking to choose again. Empty when there is no portal (on-premise). */
export const SWITCH_APP_URL = APP_PORTAL_URL ? `${APP_PORTAL_URL}/?choose=1` : "";
/** For the screens that only need "the landing" (Spanish, the product's default language). */
export const LANDING_URL = landingUrl("es");
