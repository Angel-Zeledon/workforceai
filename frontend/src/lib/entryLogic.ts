// Pure logic of the single entry of the employee chat: what the server answers about who takes a message, the pin
// the person may set, and how an agent is named on screen. The server decides (backend/internal/api/entry_route.go).

export interface EntryAgent { id: string; name: string; role: string; title: string; department: string }
export interface EntryRoute {
  action: "send" | "ask" | "none";
  agent: string;
  reason: string;
  options: string[];
  agents: EntryAgent[];
}

/** Reads the answer of the route call; anything odd is «none», never a guess. */
export function normalizeRoute(raw: unknown): EntryRoute {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const str = (x: unknown) => (typeof x === "string" ? x : "");
  const list = (x: unknown) => (Array.isArray(x) ? x.filter((s): s is string => typeof s === "string" && s !== "") : []);
  const agents = (Array.isArray(r.agents) ? r.agents : []).map((a) => {
    const o = (a && typeof a === "object" ? a : {}) as Record<string, unknown>;
    return { id: str(o.id), name: str(o.name), role: str(o.role), title: str(o.title), department: str(o.department) };
  }).filter((a) => a.id);
  const action = r.action === "send" && str(r.agent) ? "send" : r.action === "ask" && list(r.options).length > 1 ? "ask" : "none";
  return { action, agent: action === "send" ? str(r.agent) : "", reason: str(r.reason), options: action === "ask" ? list(r.options) : [], agents };
}

/** «Ana (Contabilidad)»: the name and, when there is one, the department. */
export function answeredLabel(a: Pick<EntryAgent, "name" | "department"> | undefined): string {
  if (!a || !a.name) return "";
  const first = a.name.split(" ")[0] || a.name;
  return a.department ? `${first} (${a.department})` : first;
}

/** What names an agent on a button of the question: its department, else its position, else its name. */
export function optionLabel(a: Pick<EntryAgent, "name" | "title" | "department"> | undefined): string {
  return a?.department || a?.title || a?.name || "";
}

/** «a», «a y b», «a, b o c» is built on screen with the words of the language; this gives the labels, without repeats. */
export function questionLabels(ids: string[], agents: EntryAgent[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const id of ids) {
    const l = optionLabel(agents.find((a) => a.id === id));
    if (l && !seen.has(l)) { seen.add(l); out.push(l); }
  }
  return out;
}

const PIN_KEY = "aiw.entry.pin";
interface Store { getItem(k: string): string | null; setItem(k: string, v: string): void; removeItem(k: string): void }

/** The agent the person pinned, if it is still one of theirs (a pin on an agent they lost is dropped). */
export function loadPin(store: Store | null | undefined, user: string, mine: string[]): string {
  try {
    const id = store?.getItem(`${PIN_KEY}.${user}`) ?? "";
    return id && mine.includes(id) ? id : "";
  } catch { return ""; }
}

export function savePin(store: Store | null | undefined, user: string, id: string): void {
  try {
    if (id) store?.setItem(`${PIN_KEY}.${user}`, id);
    else store?.removeItem(`${PIN_KEY}.${user}`);
  } catch { /* a pin that cannot be saved lasts until the page closes */ }
}

/** The pin after the person presses «Fijar a Ana»: pressing it again on the same agent unpins. */
export function togglePin(pinned: string, id: string): string {
  return pinned === id ? "" : id;
}
