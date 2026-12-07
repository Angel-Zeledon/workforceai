import { create } from "zustand";
import { MOCK } from "./config";
import { call } from "./api";
import { FULL_HOME, normalizeHome, type HomeView } from "./homeLogic";

/** GET /me/home: three levels (docs/superpowers/specs/2026-12-06-vista-simple-y-ensenale-una-vez-design.md): the person
 *  chats with their agents, a department lead lands on their department, direction lands on the panel of every department (/direccion). */
export type { HomeView };

const FULL_KEY = "wf.home.full"; // a simple person who chose "Ver la app completa" on this device

interface HomeState {
  home: HomeView | null;
  loaded: boolean;
  /** the person asked for the full app on this device (only matters when their home is simple) */
  preferFull: boolean;
  load: () => Promise<void>;
  setPreferFull: (on: boolean) => void;
}

export const useHome = create<HomeState>((set, get) => ({
  home: null,
  loaded: false,
  preferFull: false,
  load: async () => {
    if (get().loaded) return;
    let preferFull = false;
    try { preferFull = localStorage.getItem(FULL_KEY) === "1"; } catch { /* private mode */ }
    if (MOCK) { set({ home: { ...FULL_HOME }, loaded: true, preferFull }); return; }
    try {
      const h = await call<HomeView>("GET", "/me/home");
      set({ home: normalizeHome(h), loaded: true, preferFull });
    } catch {
      set({ home: { ...FULL_HOME }, loaded: true, preferFull }); // an older backend: the office as before
    }
  },
  setPreferFull: (on) => {
    try { localStorage.setItem(FULL_KEY, on ? "1" : "0"); } catch { /* ignore */ }
    set({ preferFull: on });
  },
}));

/** "/" sends whoever has a simple home (and did not ask for the full app) to /asistente. */
export function simpleHomeAgent(s: Pick<HomeState, "home" | "preferFull">): string {
  return s.home?.view === "simple" && !s.preferFull ? s.home.agent_id : "";
}
