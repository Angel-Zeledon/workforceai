"use client";
// Progress of the person in the training: always in this browser (localStorage); with a session, also on the server
// (PUT /academy/progress, GET /academy/me). Both sides are merged, so nothing marked offline is lost.
import { useEffect } from "react";
import { create } from "zustand";
import { bootstrapAuth, useSession } from "../session";
import { academyApi } from "./api";
import { mergeProgress } from "./logic";
import type { CertState, TrainingState } from "./types";

const KEY = "wf.learn.progress.v1";
const readLocal = (): string[] => { try { const a = JSON.parse(localStorage.getItem(KEY) || "[]"); return Array.isArray(a) ? a.filter((x) => typeof x === "string") : []; } catch { return []; } };
const writeLocal = (s: Set<string>) => { try { localStorage.setItem(KEY, JSON.stringify([...s])); } catch { /* private mode */ } };

interface LearnState {
  done: Set<string>;
  certs: CertState[];
  /** the completion record of the employee training (undefined until the server answers) */
  training: TrainingState | undefined;
  /** local progress was read (so the screens do not flash "0 %") */
  ready: boolean;
  /** the server answered at least once */
  synced: boolean;
  loadLocal: () => void;
  loadServer: () => Promise<void>;
  mark: (key: string, done: boolean, signedIn: boolean) => Promise<void>;
  /** records the completion (or the review of the changes); resolves to the new state */
  completeTraining: () => Promise<TrainingState>;
}

export const useLearn = create<LearnState>((set, get) => ({
  done: new Set(), certs: [], training: undefined, ready: false, synced: false,
  loadLocal: () => { if (!get().ready) set({ done: new Set(readLocal()), ready: true }); },
  loadServer: async () => {
    try {
      const me = await academyApi.me();
      const local = get().done;
      const merged = mergeProgress(local, me.progress);
      writeLocal(merged);
      set({ done: merged, certs: me.certs ?? [], training: me.training, synced: true });
      // what this device marked and the server does not have yet goes up (fire and forget)
      const server = new Set(me.progress);
      for (const k of local) if (!server.has(k)) academyApi.setProgress(k, true).catch(() => undefined);
    } catch { /* offline or no session: the local progress stands */ }
  },
  mark: async (key, done, signedIn) => {
    const next = new Set(get().done);
    if (done) next.add(key); else next.delete(key);
    writeLocal(next);
    set({ done: next });
    if (signedIn) { try { await academyApi.setProgress(key, done); } catch { /* kept locally; it goes up on the next visit */ } }
  },
  completeTraining: async () => {
    const training = await academyApi.completeTraining();
    set({ training });
    return training;
  },
}));

/** Who is looking: a session of the app (or the open demo) can save to the server and take the exam. */
export function useLearnAuth() {
  const status = useSession((s) => s.status);
  const role = useSession((s) => s.role);
  useEffect(() => { void bootstrapAuth(); }, []);
  const signedIn = status === "authenticated" || status === "disabled";
  return { status, role, signedIn, loading: status === "loading", isAdmin: role === "owner" || role === "admin" };
}

/** Loads the progress of this device and, with a session, the server's. */
export function useLearnProgress() {
  const { signedIn, loading } = useLearnAuth();
  const st = useLearn();
  useEffect(() => { st.loadLocal(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (st.ready && signedIn && !loading) void st.loadServer(); }, [st.ready, signedIn, loading]); // eslint-disable-line react-hooks/exhaustive-deps
  return { done: st.done, certs: st.certs, training: st.training, completeTraining: st.completeTraining, ready: st.ready, signedIn, loading, mark: (k: string, d: boolean) => st.mark(k, d, signedIn) };
}
