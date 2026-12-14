/**
 * Bridge between plain code (zustand stores, handlers) and the Next.js router.
 * AppShell registers the router; `go()` navigates to a real route (browser history, deep links).
 */
let navigator: ((href: string) => void) | null = null;
export const setNavigator = (fn: ((href: string) => void) | null) => { navigator = fn; };
export function go(href: string) {
  if (navigator) navigator(href);
  else if (typeof window !== "undefined") window.location.assign(href);
}

/** «Nueva conversación» in the sidebar tells the chat on screen to start a clean one (from another screen it goes to /asistente?new=1). */
export const NEW_CHAT_EVENT = "wf:new-chat";

/** Focus an agent and navigate to the office ("/"); the selection lives in the global store and survives the route change. */
export function openInOffice(agentId: string, select: (id: string) => void) {
  select(agentId);
  go("/");
}

/** Sections of the app: route, i18n label key and icon. Settings is a section too (bottom of the menu). */
export const SECTIONS = [
  { id: "office", href: "/", label: "nav.office", icon: "office" },
  { id: "pending", href: "/needs-you", label: "nav.needsYou", icon: "bell" }, // "Te necesitan": everything that waits for you
  { id: "chats", href: "/chats", label: "nav.chats", icon: "chat" },
  { id: "projects", href: "/projects", label: "nav.projects", icon: "flag" },
  { id: "xreq", href: "/pedidos", label: "xreq.nav", icon: "briefcase" }, // pedidos entre departamentos
  { id: "people", href: "/personas", label: "personas.nav", icon: "users" }, // personas a mi cargo y equipos de proyecto
  { id: "offices", href: "/offices", label: "nav.offices", icon: "grid" }, // oficinas, organigrama, reglas, equipos listos
  { id: "agents", href: "/agents", label: "nav.agents", icon: "bot" }, // directorio de agentes y puestos
  { id: "goals", href: "/goals", label: "nav.goals", icon: "checkbox" },
  { id: "customers", href: "/clients", label: "nav.customers", icon: "briefcase" },
  { id: "drive", href: "/files", label: "nav.drive", icon: "folder" },
  { id: "meetings", href: "/meetings", label: "nav.meetings", icon: "calendar" }, // meetings
  { id: "skills", href: "/skills", label: "nav.skills", icon: "layers" },
  { id: "catalog", href: "/catalogo", label: "nav.catalog", icon: "layers" },
  { id: "connections", href: "/connections", label: "nav.connections", icon: "plug" },
  { id: "shop", href: "/shop", label: "nav.shop", icon: "bag" },
  { id: "settings", href: "/settings", label: "nav.settings", icon: "settings" },
  // company accounts only (D2): the department's own Drive
  { id: "department", href: "/d", label: "nav.department", icon: "folder" }, // "Archivos de la oficina"
] as const;
export type Section = (typeof SECTIONS)[number];
/** The sections of the table plus the ones of the new sidebar: the chat, «Mi departamento» (/departamento) and «Empresa» (/empresa). */
export type SectionId = Section["id"] | "dashboard" | "assistant" | "mydept" | "company" | "createAgent";

/** The grouped menu (proposal 5.2): what you do every day, your company, what agents know and use; extras at the bottom. */
export const NAV_GROUPS: { id: "day" | "company" | "teach" | "bottom"; label: string | null; items: Section["id"][] }[] = [
  { id: "day", label: "nav.group.day", items: ["office", "pending", "chats", "projects"] },
  { id: "company", label: "nav.group.company", items: ["offices", "xreq", "people", "agents", "goals", "customers", "drive", "meetings"] },
  { id: "teach", label: "nav.group.teach", items: ["skills", "catalog", "connections"] },
  { id: "bottom", label: null, items: ["shop", "settings"] },
];

/** Company accounts: a short menu led by their department; everything else folds under "More". */
const COMPANY_MAIN: Section["id"][] = ["department", "pending", "offices", "agents", "skills", "settings"];

/** The menu groups with their sections; the shop only where the rewards system is on. */
export function navGroups({ shopAvailable, company = false }: { shopAvailable: boolean; company?: boolean }) {
  const pick = (ids: Section["id"][]) => ids.filter((id) => id !== "shop" || shopAvailable).map((id) => SECTIONS.find((s) => s.id === id)!);
  if (company) {
    const rest = NAV_GROUPS.flatMap((g) => g.items).filter((id) => !COMPANY_MAIN.includes(id));
    return [
      { id: "main" as const, label: null as string | null, items: pick(COMPANY_MAIN) },
      { id: "more" as const, label: "nav.group.more" as string | null, items: pick(rest) },
    ];
  }
  return NAV_GROUPS.map((g) => ({ ...g, items: pick(g.items) }));
}

export function sectionOf(pathname: string): SectionId {
  if (pathname.startsWith("/dashboard")) return "dashboard";
  if (pathname === "/asistente" || pathname.startsWith("/asistente/")) return "assistant";
  if (pathname === "/departamento" || pathname.startsWith("/departamento/")) return "mydept";
  if (pathname === "/empresa" || pathname.startsWith("/empresa/")) return "company";
  if (pathname === "/d" || pathname.startsWith("/d/")) return "department";
  if (pathname.startsWith("/approvals") || pathname.startsWith("/needs-you")) return "pending";
  if (pathname.startsWith("/pedidos")) return "xreq";
  if (pathname.startsWith("/personas")) return "people";
  if (pathname.startsWith("/chats")) return "chats";
  if (pathname.startsWith("/projects")) return "projects";
  if (pathname.startsWith("/offices") || pathname.startsWith("/teams") || pathname.startsWith("/direccion")) return "offices"; // /teams is now inside Oficinas
  if (pathname.startsWith("/agents") || pathname.startsWith("/org")) return "agents"; // /org is now Agentes or Oficinas
  if (pathname.startsWith("/goals")) return "goals";
  if (pathname.startsWith("/clients")) return "customers";
  if (pathname.startsWith("/meetings")) return "meetings"; // meetings
  if (pathname.startsWith("/files")) return "drive";
  if (pathname.startsWith("/skills")) return "skills";
  if (pathname.startsWith("/catalogo")) return "catalog";
  if (pathname === "/crear-agente" || pathname.startsWith("/crear-agente/")) return "createAgent";
  if (pathname.startsWith("/connections")) return "connections";
  if (pathname.startsWith("/shop")) return "shop";
  if (pathname.startsWith("/settings")) return "settings";
  return "office";
}

/**
 * Where the old `/teams` address lands: the same query on `/offices`, where the ready-to-hire teams gallery now lives
 * (`?team=`, `?pack=`, `?template=` keep opening the same preview).
 */
export function teamsRedirectTarget(search: string): string {
  const q = search.replace(/^\?/, "");
  return q ? `/offices?${q}` : "/offices";
}
