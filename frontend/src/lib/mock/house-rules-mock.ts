import type { RulesScope, RulesVersion, RulesView } from "../houseRulesLogic";

/** Demo (NEXT_PUBLIC_MOCK=true): "Cómo trabajamos" kept in memory, same shapes as /rules (backend/internal/api/house_rules.go).
 *  The demo viewer is direction, so every layer can be written. */
const MAX = 4000;
const store = new Map<string, RulesVersion[]>();
const key = (scope: RulesScope, ref: string) => `${scope}|${scope === "company" ? "" : ref}`;
const rows = (scope: RulesScope, ref: string) => store.get(key(scope, ref)) ?? [];

function seed() {
  if (store.size) return;
  const at = (h: number) => new Date(Date.now() - h * 3600_000).toISOString();
  const v = (scope: RulesScope, ref: string, version: number, body: string, who: string, h: number, restored_from?: number): RulesVersion =>
    ({ id: `hr_${scope}${ref}${version}`, scope, ref, version, body, author_id: who, author_name: who, created_at: at(h), restored_from });
  store.set(key("company", ""), [
    v("company", "", 1, "Escribe siempre en español y tutea a los clientes.", "Ana Mora", 72),
    v("company", "", 2, "Escribe siempre en español y tutea a los clientes.\nFirma como «Equipo Acme».\nNunca compartas datos de nómina ni contraseñas.\nSi una cifra no está en un archivo, dilo en vez de estimarla.", "Ana Mora", 30),
  ]);
}

export const mockRules = {
  get(scope: RulesScope, ref: string): RulesView {
    seed();
    const cur = rows(scope, ref).at(-1);
    return { scope, ref: scope === "company" ? "" : ref, name: "", body: cur?.body ?? "", version: cur?.version ?? 0, author_name: cur?.author_name, updated_at: cur?.created_at, can_write: true, max_chars: MAX };
  },
  set(scope: RulesScope, ref: string, body: string, restoredFrom?: number): RulesVersion {
    seed();
    const text = body.replace(/\r\n?/g, "\n").trim();
    if ([...text].length > MAX) throw Object.assign(new Error("PUT /rules -> 400"), { status: 400 });
    const list = rows(scope, ref);
    if (list.at(-1)?.body === text) return list.at(-1)!;
    const next: RulesVersion = { id: `hr_${Date.now()}`, scope, ref: scope === "company" ? "" : ref, version: list.length + 1, body: text, author_id: "demo", author_name: "Tú", created_at: new Date().toISOString(), restored_from: restoredFrom };
    store.set(key(scope, ref), [...list, next]);
    return next;
  },
  history(scope: RulesScope, ref: string): RulesVersion[] {
    seed();
    return [...rows(scope, ref)].reverse();
  },
  restore(scope: RulesScope, ref: string, version: number): RulesVersion {
    seed();
    const old = rows(scope, ref).find((v) => v.version === version);
    if (!old) throw Object.assign(new Error("POST /rules/restore -> 404"), { status: 404 });
    return mockRules.set(scope, ref, old.body, version);
  },
};
