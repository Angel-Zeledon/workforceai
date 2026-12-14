// Brand sounds, synthesized with the Web Audio API: no audio files, no licences, nothing to download (works on-premise
// and offline). The motif, notes, timings and gains live in brandSoundLogic.ts (SOUNDS) and docs/brand/sonidos.md.
//
// Signal: oscillator -> envelope gain (10 ms attack, exponential release) -> dry bus + short echo (delay 130 ms,
// feedback 0.3, low-pass 2.4 kHz, level = spec.tail) -> destination. Peak gain <= 0.12.
//
// Browser autoplay policy: the AudioContext is created / resumed only after a user gesture (armBrandAudio listens for
// the first click or key). A sound asked before that is held for a few seconds and plays on the first gesture;
// if the browser still blocks it, it stays silent without any error.
import { SOUNDS, peakGain, type SoundId } from "./brandSoundLogic";

let ctx: AudioContext | null = null;
let dry: GainNode | null = null;
let echoIn: GainNode | null = null;
let armed = false;
let held: { id: SoundId; volume: number; until: number } | null = null;

function makeContext(): AudioContext | null {
  if (ctx) return ctx;
  try {
    const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AC) return null;
    const c = new AC();
    dry = c.createGain();
    echoIn = c.createGain();
    const delay = c.createDelay(0.5); delay.delayTime.value = 0.13;
    const fb = c.createGain(); fb.gain.value = 0.3;
    const lp = c.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = 2400;
    dry.connect(c.destination);
    echoIn.connect(delay); delay.connect(lp); lp.connect(fb); fb.connect(delay); lp.connect(c.destination);
    ctx = c;
    return c;
  } catch { return null; }
}

function synth(c: AudioContext, id: SoundId, volume: number) {
  const spec = SOUNDS[id];
  const peak = peakGain(id, volume);
  if (peak <= 0 || !dry || !echoIn) return;
  const t0 = c.currentTime + 0.02;
  for (const n of spec.notes) {
    const osc = c.createOscillator(); osc.type = n.wave; osc.frequency.value = n.hz;
    const g = c.createGain();
    const start = t0 + n.at / 1000, end = start + n.dur / 1000;
    g.gain.setValueAtTime(0.0001, start);
    g.gain.exponentialRampToValueAtTime(peak * n.level, start + 0.01);
    g.gain.exponentialRampToValueAtTime(0.0001, end + 0.06);
    const send = c.createGain(); send.gain.value = spec.tail;
    osc.connect(g); g.connect(dry); g.connect(send); send.connect(echoIn);
    osc.start(start); osc.stop(end + 0.1);
  }
}

function run(id: SoundId, volume: number) {
  const c = makeContext();
  if (!c) return;
  const go = () => { try { synth(c, id, volume); } catch { /* unsupported: stay silent */ } };
  if (c.state === "suspended") c.resume().then(go).catch(() => { /* still blocked by the browser */ });
  else go();
}

/** Listens for the first user gesture to unlock audio (and plays a sound that was waiting for it). Safe to call many times. */
export function armBrandAudio() {
  if (armed || typeof window === "undefined") return;
  armed = true;
  const unlock = () => {
    window.removeEventListener("pointerdown", unlock, true);
    window.removeEventListener("keydown", unlock, true);
    makeContext();
    const h = held; held = null;
    if (h && Date.now() < h.until) run(h.id, h.volume);
    else if (ctx?.state === "suspended") void ctx.resume().catch(() => { /* blocked */ });
  };
  window.addEventListener("pointerdown", unlock, true);
  window.addEventListener("keydown", unlock, true);
}

/** Plays a brand sound. Before any user gesture it waits (up to 15 s) for the first one; it never throws. */
export function playBrandSound(id: SoundId, volume: number) {
  if (typeof window === "undefined") return;
  try {
    const ua = (navigator as Navigator & { userActivation?: { hasBeenActive: boolean } }).userActivation;
    if (!ctx && ua && !ua.hasBeenActive) { held = { id, volume, until: Date.now() + 15000 }; armBrandAudio(); return; }
    run(id, volume);
  } catch { /* never break the app for a sound */ }
}
