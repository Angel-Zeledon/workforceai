"use client";
// State of the voice mode: whether the full-screen mode is open, what the company allows (GET /voice/mode) and the person's own
// preferences (kept on this device only).
import { create } from "zustand";
import { assistApi, type VoiceModeInfo } from "./uiActions/api";
import { DEFAULT_VOICE_PREFS, normalizeVoicePrefs, type VoicePrefs } from "./voiceModeLogic";

const KEY = "wf.voice.prefs";

interface VoiceModeState {
  open: boolean;
  info: VoiceModeInfo | null;
  prefs: VoicePrefs;
  setOpen: (v: boolean) => void;
  load: (office?: string) => Promise<void>;
  setPrefs: (p: Partial<VoicePrefs>) => void;
}

const readPrefs = (): VoicePrefs => {
  try { return normalizeVoicePrefs(JSON.parse(window.localStorage.getItem(KEY) ?? "null")); } catch { return DEFAULT_VOICE_PREFS; }
};

export const useVoiceMode = create<VoiceModeState>((set, get) => ({
  open: false,
  info: null,
  prefs: DEFAULT_VOICE_PREFS,
  setOpen: (v) => set({ open: v }),
  load: async (office = "general") => {
    set({ prefs: typeof window === "undefined" ? DEFAULT_VOICE_PREFS : readPrefs() });
    try { set({ info: await assistApi.mode(office) }); } catch { set({ info: null }); }
  },
  setPrefs: (p) => {
    const next = normalizeVoicePrefs({ ...get().prefs, ...p });
    set({ prefs: next });
    try { window.localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* private mode: the choice lasts until the tab closes */ }
  },
}));
