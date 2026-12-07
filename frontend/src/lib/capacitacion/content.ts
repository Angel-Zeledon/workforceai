// Loader of the route content (src/content/capacitacion/<ruta>.json, written apart from this code). A route whose
// file does not exist yet is simply "not available" (the home shows it as "Próximamente"), never an error.
import { MOCK } from "../config";
import { RUTA_IDS, type Ruta, type RutaId } from "./types";

const cache = new Map<string, Ruta | null>();

/** The minimum a file must have to be shown: a damaged file is treated as missing instead of breaking the screens. */
export function isRuta(x: unknown): x is Ruta {
  const r = x as Ruta | null;
  return !!r && typeof r.id === "string" && typeof r.titulo === "string" && Array.isArray(r.modulos) && r.modulos.length > 0
    && r.modulos.every((m) => m && typeof m.id === "string" && Array.isArray(m.unidades) && m.unidades.length > 0
      && m.unidades.every((u) => u && typeof u.id === "string" && Array.isArray(u.bloques)) && Array.isArray(m.practica));
}

export const isRutaId = (s: string): s is RutaId => (RUTA_IDS as string[]).includes(s);

export async function loadRuta(id: string): Promise<Ruta | null> {
  if (!isRutaId(id)) return null;
  if (cache.has(id)) return cache.get(id) ?? null;
  let out: Ruta | null = null;
  try {
    // a template path: the bundler makes a context of the folder, so a file that is not there yet rejects at runtime
    const mod = await import(`../../content/capacitacion/${id}.json`);
    const data = (mod as { default?: unknown }).default ?? mod;
    if (isRuta(data)) out = data;
  } catch { /* no file yet */ }
  // the demo (mock) mode shows a small example route when the real one is not there; removed from production builds
  if (!out && MOCK && id === "empleado") out = (await import("./fixture")).FIXTURE_RUTA;
  cache.set(id, out);
  return out;
}

export async function loadAllRutas(): Promise<Record<RutaId, Ruta | null>> {
  const all = await Promise.all(RUTA_IDS.map((id) => loadRuta(id)));
  return { empleado: all[0], lider: all[1], direccion: all[2] };
}
