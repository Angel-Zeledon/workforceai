// Calls of the voice mode and the interface assistant. Contract: backend/internal/api/voice_mode.go.
import { call, ApiError } from "../api";
import { API_URL } from "../config";
import { authFetch } from "../session";
import type { Plan, PlanRequest } from "./types";

export interface VoiceModeInfo {
  /** the company allows voice */
  enabled: boolean;
  /** …and the interface assistant */
  ui_control: boolean;
  can_change: boolean;
  dictation: { device: boolean; server: boolean; reason?: string };
  speak: { device: boolean; server: boolean; reason?: string };
  settings: { enabled: boolean; ui_control: boolean; server_speech: boolean };
}

const id = encodeURIComponent;

export const assistApi = {
  mode: (office: string) => call<VoiceModeInfo>("GET", `/voice/mode?office=${id(office || "general")}`),
  saveSettings: (s: { enabled: boolean; ui_control: boolean; server_speech: boolean }) => call<unknown>("PUT", "/voice/settings", s),
  plan: (b: PlanRequest) => call<Plan>("POST", "/assist/plan", b),
  /** ids only: what the screen did with a plan (never words) */
  event: (b: { kind: "ran" | "confirmed" | "declined" | "undone" | "ask" | "speak_device"; via: "voice" | "text"; form?: string; action?: string; steps?: string[] }) =>
    authFetch(`${API_URL}/assist/event`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b), cache: "no-store" }).then(() => undefined, () => undefined),
  /** the platform's voice: the audio comes back as a blob and is played from memory, never stored */
  speak: async (text: string, lang: string, office: string): Promise<Blob> => {
    const res = await authFetch(`${API_URL}/voice/speak?office=${id(office || "general")}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, lang }), cache: "no-store" });
    if (!res.ok) {
      let code: string | undefined;
      try { code = (JSON.parse(await res.text()) as { code?: string }).code; } catch { /* no JSON */ }
      throw new ApiError(`POST /voice/speak -> ${res.status}`, res.status, code);
    }
    return res.blob();
  },
};
