"use client";
// Browser side of the voice mode: listening (the browser's own recognition when it runs on this computer, otherwise recording that
// goes to the platform's transcription under the department's rules) and speaking (the browser's voice by default, the platform's
// only when the company allows it). Nothing is stored: audio lives in memory until it is sent or dropped.
import { voiceApi } from "./automationApi";
import { pickAudioMime } from "./automationLogic";
import { assistApi } from "./uiActions/api";
import { langTag, pickVoice, type VoiceInfo } from "./voiceModeLogic";

type SR = { start: () => void; stop: () => void; abort: () => void; lang: string; continuous: boolean; interimResults: boolean; processLocally?: boolean; onresult: ((e: any) => void) | null; onend: (() => void) | null; onerror: ((e: any) => void) | null };
const recognitionCtor = (): (new () => SR) | null => {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: new () => SR; webkitSpeechRecognition?: new () => SR };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
};
export const hasBrowserRecognition = (): boolean => !!recognitionCtor();
export const hasRecorder = (): boolean => typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";

export interface Listener { stop: () => void }
export interface ListenOpts {
  mode: "device" | "server";
  lang: string; // es | en | pt
  office: string;
  onInterim?: (text: string) => void;
  onFinal: (text: string) => void;
  /** the microphone was not allowed or failed */
  onError: (kind: "denied" | "failed" | "empty") => void;
  onEnd?: () => void;
}

/** Starts listening for ONE utterance. The listener ends by itself on silence. */
export function listen(o: ListenOpts): Listener {
  return o.mode === "device" ? listenDevice(o) : listenServer(o);
}

function listenDevice(o: ListenOpts): Listener {
  const Ctor = recognitionCtor();
  if (!Ctor) { o.onError("failed"); return { stop: () => {} }; }
  const r = new Ctor();
  r.lang = langTag(o.lang); r.processLocally = true; r.interimResults = true; r.continuous = false;
  let got = false;
  r.onresult = (e: any) => {
    const parts = Array.from(e.results as ArrayLike<any>);
    const txt = parts.map((x) => x[0]?.transcript ?? "").join(" ").trim();
    const final = parts.length > 0 && parts[parts.length - 1].isFinal;
    if (!txt) return;
    if (final) { got = true; o.onFinal(txt); } else o.onInterim?.(txt);
  };
  r.onerror = (e: any) => { if (e?.error === "not-allowed" || e?.error === "service-not-allowed") o.onError("denied"); else if (e?.error !== "no-speech" && e?.error !== "aborted") o.onError("failed"); };
  r.onend = () => { if (!got) o.onError("empty"); o.onEnd?.(); };
  try { r.start(); } catch { o.onError("failed"); }
  return { stop: () => { try { r.abort(); } catch { /* already over */ } } };
}

function listenServer(o: ListenOpts): Listener {
  let stopped = false;
  let finish: () => void = () => {};
  (async () => {
    let stream: MediaStream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch { o.onError("denied"); o.onEnd?.(); return; }
    const mime = pickAudioMime((m) => MediaRecorder.isTypeSupported(m));
    const mr = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    const chunks: Blob[] = [];
    mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    // silence detector: ends the recording ~1.3 s after the person stopped talking (or after 25 s)
    const Ctx = (window as unknown as { AudioContext?: typeof AudioContext; webkitAudioContext?: typeof AudioContext }).AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    let timer = 0;
    let ctx: AudioContext | null = null;
    finish = () => { if (mr.state !== "inactive") mr.stop(); };
    if (Ctx) {
      ctx = new Ctx();
      const an = ctx.createAnalyser(); an.fftSize = 1024;
      ctx.createMediaStreamSource(stream).connect(an);
      const buf = new Uint8Array(an.fftSize);
      let heard = false; let quietSince = performance.now(); const t0 = performance.now();
      timer = window.setInterval(() => {
        an.getByteTimeDomainData(buf);
        let sum = 0; for (const v of buf) sum += (v - 128) * (v - 128);
        const rms = Math.sqrt(sum / buf.length);
        const now = performance.now();
        if (rms > 6) { heard = true; quietSince = now; }
        if ((heard && now - quietSince > 1300) || now - t0 > 25000 || (!heard && now - t0 > 8000)) finish();
      }, 100);
    }
    mr.onstop = async () => {
      window.clearInterval(timer); stream.getTracks().forEach((x) => x.stop()); void ctx?.close();
      if (stopped) { o.onEnd?.(); return; }
      try {
        const txt = await voiceApi.transcribe(new Blob(chunks, { type: mr.mimeType || "audio/webm" }), o.office, o.lang);
        if (txt.trim()) o.onFinal(txt.trim()); else o.onError("empty");
      } catch { o.onError("failed"); }
      o.onEnd?.();
    };
    mr.start();
    if (stopped) finish();
  })();
  return { stop: () => { stopped = true; finish(); } };
}

// ---- speaking ----

let current: { cancel: () => void } | null = null;
export const cancelSpeech = () => { current?.cancel(); current = null; };

export function browserVoices(): VoiceInfo[] {
  if (typeof speechSynthesis === "undefined") return [];
  return speechSynthesis.getVoices().map((v) => ({ name: v.name, lang: v.lang, localService: v.localService, default: v.default }));
}
export const canSpeakOnDevice = (): boolean => typeof speechSynthesis !== "undefined" && typeof SpeechSynthesisUtterance !== "undefined";

export interface SpeakOpts { lang: string; voice?: string; platform?: boolean; office: string }

/** Reads `text` aloud. Resolves when it finished or was cancelled (cancelSpeech). Never throws: if it cannot speak, the text is
 *  already on screen. */
export function speak(text: string, o: SpeakOpts): Promise<void> {
  cancelSpeech();
  if (!text.trim()) return Promise.resolve();
  return new Promise<void>((resolve) => {
    let done = false;
    const end = () => { if (!done) { done = true; if (current === handle) current = null; resolve(); } };
    const handle = { cancel: () => { try { speechSynthesis?.cancel(); } catch { /* none */ } audio?.pause(); end(); } };
    let audio: HTMLAudioElement | null = null;
    current = handle;
    const device = () => {
      if (!canSpeakOnDevice()) { end(); return; }
      const u = new SpeechSynthesisUtterance(text);
      u.lang = langTag(o.lang);
      const v = pickVoice(browserVoices(), u.lang, o.voice);
      if (v) { const real = speechSynthesis.getVoices().find((x) => x.name === v.name); if (real) u.voice = real; }
      u.onend = end; u.onerror = end;
      speechSynthesis.speak(u);
    };
    if (o.platform) {
      assistApi.speak(text, o.lang, o.office).then((blob) => {
        if (done) return;
        const url = URL.createObjectURL(blob);
        audio = new Audio(url);
        const clean = () => { URL.revokeObjectURL(url); end(); };
        audio.onended = clean; audio.onerror = () => { URL.revokeObjectURL(url); if (!done) device(); };
        void audio.play().catch(() => { URL.revokeObjectURL(url); device(); });
      }).catch(() => device()); // not allowed or unavailable: the browser's voice, or just the text
    } else device();
  });
}
