"use client";
// The only place that decides when a brand sound plays (screens never call the synth). Mounted once, in AppShell.
// Events come from stores that already exist: requests done, approvals granted, the "Te necesitan" count and the
// session. Settings are per person (this device); there is no organization-level UI store yet, so the company-wide
// switch is not available (see docs/brand/sonidos.md).
import { useEffect } from "react";
import { create } from "zustand";
import { useStore } from "./store";
import { useNeedsYou } from "./needsYou";
import { useSession } from "./session";
import { armBrandAudio, playBrandSound } from "./brandSound";
import {
  DEFAULT_SOUND_SETTINGS, createLimiter, mayPlay, mergeSoundSettings, soundForEvent, takeWelcome,
  type BrandEvent, type BrandSoundSettings, type SoundId,
} from "./brandSoundLogic";

const KEY = "wf.sounds.v1";
const load = (): BrandSoundSettings => {
  try { return mergeSoundSettings(JSON.parse(window.localStorage.getItem(KEY) ?? "null")); } catch { return DEFAULT_SOUND_SETTINGS; }
};

interface SoundsState { settings: BrandSoundSettings; hydrated: boolean; hydrate: () => void; set: (p: Partial<BrandSoundSettings>) => void; setSound: (id: SoundId, on: boolean) => void }
export const useSoundSettings = create<SoundsState>((set, get) => ({
  settings: DEFAULT_SOUND_SETTINGS, hydrated: false,
  hydrate: () => { if (!get().hydrated) set({ settings: load(), hydrated: true }); },
  set: (p) => { const settings = mergeSoundSettings({ ...get().settings, ...p }); set({ settings }); try { window.localStorage.setItem(KEY, JSON.stringify(settings)); } catch { /* private mode */ } },
  setSound: (id, on) => get().set({ perSound: { ...get().settings.perSound, [id]: on } }),
}));

const limiter = createLimiter(2000);
let welcomeDone = false;

/** Plays the sound of an app event if the person's settings and the rate limit allow it. */
export function emitBrandEvent(e: BrandEvent) {
  const id = soundForEvent(e);
  if (!id) return;
  const settings = useSoundSettings.getState().settings;
  const tabVisible = typeof document === "undefined" || document.visibilityState !== "hidden";
  if (!mayPlay(id, { settings, tabVisible })) return;
  if (!limiter.allow(Date.now())) return;
  playBrandSound(id, settings.volume);
}

/** «Probar» buttons of Settings: ignores the per-sound toggle and the rate limit (the person asked to hear it). */
export function previewBrandSound(id: SoundId) { playBrandSound(id, useSoundSettings.getState().settings.volume || DEFAULT_SOUND_SETTINGS.volume); }

export function useBrandSounds() {
  const status = useSession((s) => s.status);
  useEffect(() => { useSoundSettings.getState().hydrate(); armBrandAudio(); }, []);

  // welcome: once per session, after the person is in
  useEffect(() => {
    if (welcomeDone || (status !== "authenticated" && status !== "disabled")) return;
    welcomeDone = true;
    let store: Storage | null = null;
    try { store = window.sessionStorage; } catch { /* blocked */ }
    if (!takeWelcome(store)) return;
    const t = setTimeout(() => emitBrandEvent({ kind: "login" }), 700);
    return () => clearTimeout(t);
  }, [status]);

  // live events: only what changes after the first seconds (the initial load must not sound)
  useEffect(() => {
    let ready = false;
    const arm = setTimeout(() => { ready = true; }, 4000);
    const unStore = useStore.subscribe((s, prev) => {
      if (!ready) return;
      for (const [id, r] of Object.entries(s.requests)) {
        const before = prev.requests[id];
        if (!before) { emitBrandEvent({ kind: "message.sent" }); continue; }
        if (before.status !== "done" && r.status === "done") emitBrandEvent({ kind: "request.done" });
      }
      for (const [id, a] of Object.entries(s.approvals)) {
        if (prev.approvals[id]?.status === "pending" && a.status === "approved") emitBrandEvent({ kind: "approval.granted" });
      }
    });
    const unNeeds = useNeedsYou.subscribe((s, prev) => {
      if (ready && s.count !== prev.count) emitBrandEvent({ kind: "needsYou", from: prev.count, to: s.count });
    });
    return () => { clearTimeout(arm); unStore(); unNeeds(); };
  }, []);
}
