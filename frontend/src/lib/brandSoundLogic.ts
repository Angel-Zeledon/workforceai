// Brand sounds: the pure rules (settings, rate limiter, event -> sound). The synthesis is in brandSound.ts.
// Nothing here touches the DOM or the audio, so node --test can run it (brandSoundLogic.test.mjs).

export type SoundId = "welcome" | "success" | "attention" | "sent";
export const SOUND_IDS: SoundId[] = ["welcome", "success", "attention", "sent"];

/**
 * THE MOTIF (documented for design in docs/brand/sonidos.md). Our own short phrase, not derived from any existing
 * product sound: a warm rising major third then a fourth (C5 - E5 - A5), soft triangle/sine, gentle attack and a
 * short echo tail. The other sounds are slices or softened versions of the same notes, so they sound like one brand.
 *   notes: `hz` frequency, `at` start in ms, `dur` length in ms, `wave` oscillator, `level` share of the peak (0..1).
 *   `peak` = gain at the maximum of the volume slider (always <= 0.12), `tail` = echo level (0 = none).
 */
export interface SoundNote { hz: number; at: number; dur: number; wave: "sine" | "triangle"; level: number }
export interface SoundSpec { notes: SoundNote[]; peak: number; tail: number }

const C5 = 523.25, E5 = 659.25, A5 = 880.0, A4 = 440.0, C6 = 1046.5;

export const SOUNDS: Record<SoundId, SoundSpec> = {
  // entering the app: the whole motif, the last note rings (about 540 ms)
  welcome: { peak: 0.11, tail: 0.28, notes: [
    { hz: C5, at: 0, dur: 170, wave: "triangle", level: 0.8 },
    { hz: E5, at: 120, dur: 170, wave: "triangle", level: 0.85 },
    { hz: A5, at: 240, dur: 300, wave: "sine", level: 1 },
  ] },
  // something went well: the last two notes of the motif (the "arrival"), about 350 ms
  success: { peak: 0.1, tail: 0.25, notes: [
    { hz: E5, at: 0, dur: 150, wave: "triangle", level: 0.8 },
    { hz: A5, at: 110, dur: 240, wave: "sine", level: 1 },
  ] },
  // "te necesitan": lower and softer, a minor third that rises gently and stays open (never alarming), about 380 ms
  attention: { peak: 0.08, tail: 0.3, notes: [
    { hz: A4, at: 0, dur: 190, wave: "sine", level: 0.8 },
    { hz: C5, at: 150, dur: 230, wave: "sine", level: 0.9 },
  ] },
  // message sent: a single very short tick in the motif's high octave
  sent: { peak: 0.05, tail: 0.1, notes: [{ hz: C6, at: 0, dur: 150, wave: "sine", level: 1 }] },
};

/** Total length of a sound in ms (end of its last note), without the echo tail. */
export const soundLength = (id: SoundId): number => Math.max(...SOUNDS[id].notes.map((n) => n.at + n.dur));

export interface BrandSoundSettings {
  /** master switch of the person */
  enabled: boolean;
  /** 0..1 slider; scales the peak gain of every sound */
  volume: number;
  perSound: Record<SoundId, boolean>;
  /** play "attention" even when the tab is in the background (off by default) */
  attentionInBackground: boolean;
}

/** On by default only welcome, success and attention, at low volume. `sent` is opt-in. */
export const DEFAULT_SOUND_SETTINGS: BrandSoundSettings = {
  enabled: true, volume: 0.6, attentionInBackground: false,
  perSound: { welcome: true, success: true, attention: true, sent: false },
};

/** Merges what was stored (possibly old, partial or corrupt) over the defaults; never throws. */
export function mergeSoundSettings(raw: unknown): BrandSoundSettings {
  const d = DEFAULT_SOUND_SETTINGS;
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const per = (r.perSound && typeof r.perSound === "object" ? r.perSound : {}) as Record<string, unknown>;
  const v = typeof r.volume === "number" && Number.isFinite(r.volume) ? Math.min(1, Math.max(0, r.volume)) : d.volume;
  return {
    enabled: typeof r.enabled === "boolean" ? r.enabled : d.enabled,
    volume: v,
    attentionInBackground: typeof r.attentionInBackground === "boolean" ? r.attentionInBackground : d.attentionInBackground,
    perSound: Object.fromEntries(SOUND_IDS.map((id) => [id, typeof per[id] === "boolean" ? per[id] : d.perSound[id]])) as Record<SoundId, boolean>,
  };
}

/** The gain a sound peaks at for a volume (0..1): never above the spec's peak, never above 0.12. */
export const peakGain = (id: SoundId, volume: number): number => Math.min(0.12, SOUNDS[id].peak * Math.min(1, Math.max(0, volume)));

export interface PlayContext { settings: BrandSoundSettings; tabVisible: boolean; orgDisabled?: boolean }

/** Whether a sound may play now (the rate limit is separate: createLimiter). */
export function mayPlay(id: SoundId, c: PlayContext): boolean {
  if (c.orgDisabled || !c.settings.enabled || !c.settings.perSound[id] || c.settings.volume <= 0) return false;
  if (!c.tabVisible) return id === "attention" && c.settings.attentionInBackground;
  return true;
}

/** No more than one sound per `gapMs`: whatever comes inside the window is part of the same burst and is dropped. */
export function createLimiter(gapMs = 2000) {
  let last = -Infinity;
  return { allow(now: number): boolean { if (now - last < gapMs) return false; last = now; return true; }, reset() { last = -Infinity; } };
}

export type BrandEvent =
  | { kind: "login" }
  | { kind: "request.done" }
  | { kind: "approval.granted" }
  | { kind: "needsYou"; from: number; to: number }
  | { kind: "message.sent" };

/** Which sound an app event makes (null = none). `needsYou` only when the count goes up. */
export function soundForEvent(e: BrandEvent): SoundId | null {
  switch (e.kind) {
    case "login": return "welcome";
    case "request.done": case "approval.granted": return "success";
    case "needsYou": return e.to > e.from ? "attention" : null;
    case "message.sent": return "sent";
    default: return null;
  }
}

export interface FlagStore { getItem(k: string): string | null; setItem(k: string, v: string): void }
/** The welcome sound plays once per browser session: true the first time, false afterwards. */
export function takeWelcome(store: FlagStore | null, key = "wf.sound.welcome"): boolean {
  try {
    if (!store) return true;
    if (store.getItem(key) === "1") return false;
    store.setItem(key, "1");
    return true;
  } catch { return true; }
}
