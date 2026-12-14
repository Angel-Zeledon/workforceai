// Logic of the voice mode (docs: «un botón de voz que cambia al modo voz como el de GPT o Siri»), free of React so it is tested
// on its own: the little commands the screen understands by itself, yes/no answers to a confirmation, the short spoken summary of an
// answer, the language tags and the person's own preferences (they live on the device, they are not company data).

export type Lang = "es" | "en" | "pt";

/** BCP-47 tag for the browser's recognition and voice. */
export const langTag = (l: string): string => ({ es: "es-MX", en: "en-US", pt: "pt-BR" } as Record<string, string>)[l] ?? "es-MX";

const fold = (s: string): string =>
  s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();

export type LocalIntent = "undo" | "finish" | "stop" | "repeat" | "none";

const UNDO = /^(?:deshaz(?:lo| eso| todo)?|deshacer|revierte(?: eso)?|undo(?: that| it| all)?|desfaz(?:er)?(?: isso| tudo)?|vuelve atras)$/;
const FINISH = /^(?:terminar|termina|terminar conversacion|ya termine|ya es todo|listo gracias|adios|hasta luego|finish|finish up|end|end call|that s all|goodbye|bye|done|encerrar|encerrar conversa|tchau|pronto|ate logo|chega por hoje)$/;
const STOP = /^(?:para|alto|callate|silencio|detente|stop|quiet|silence|be quiet|shut up|pare|cala a boca|silencio por favor|basta)$/;
const REPEAT = /^(?:repite(?: eso)?|otra vez|repeat(?: that)?|say that again|repita|de novo|repete)$/;

/** Commands the screen handles without asking anyone. */
export function localIntent(utterance: string): LocalIntent {
  const u = fold(utterance);
  if (UNDO.test(u)) return "undo";
  if (FINISH.test(u)) return "finish";
  if (STOP.test(u)) return "stop";
  if (REPEAT.test(u)) return "repeat";
  return "none";
}

const YES = /^(?:si )?(?:si|confirmo|si hazlo|confirmo|confirma|confirmalo|dale|ok|okay|vale|claro|adelante|hazlo|yes|yes do it|yeah|yep|confirm|go ahead|do it|sure|sim|confirme|pode|pode fazer|faca)$/;
const NO = /^(?:no|no gracias|cancela|cancelar|cancelalo|mejor no|para no|detente|nope|no thanks|cancel|do not|don t|nao|nao obrigado|melhor nao|cancele)$/;

/** The answer of the person to «¿Lo confirmas?»: only a clear yes or a clear no counts; anything else asks again. */
export function answerYesNo(utterance: string): "yes" | "no" | null {
  const u = fold(utterance);
  if (YES.test(u)) return "yes";
  if (NO.test(u)) return "no";
  return null;
}

/** Strips markdown and links so what is read aloud is plain speech. */
export function plainSpeech(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\d+[.)]\s+/gm, "")
    .replace(/^\s*\|.*\|\s*$/gm, " ")
    .replace(/https?:\/\/\S+/g, " ")
    .replace(/[*_~>#|]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** The short version of an answer to say aloud: its first sentences up to `max` characters. `more` is true when there is more
 *  on screen than was read (the caller adds «el detalle está en pantalla»). */
export function spokenSummary(text: string, max = 320): { spoken: string; more: boolean } {
  const plain = plainSpeech(text);
  if (!plain) return { spoken: "", more: /^\s*\|.*\|\s*$/m.test(text) };
  if (plain.length <= max) return { spoken: plain, more: /^\s*\|.*\|\s*$/m.test(text) }; // a table is never read out: it stays on screen
  const sentences = plain.match(/[^.!?¿¡]+[.!?]+(?:\s|$)|[^.!?]+$/g) ?? [plain];
  let out = "";
  for (const s of sentences) {
    if ((out + s).length > max && out) break;
    out += s;
    if (out.length >= max) break;
  }
  if (!out) out = plain.slice(0, max);
  if (out.length > max) out = `${out.slice(0, max).replace(/\s+\S*$/, "")}…`;
  return { spoken: out.trim(), more: true };
}

/** What the browser's voices offer, narrowed to the language, local voices first (they work offline and send nothing). */
export interface VoiceInfo { name: string; lang: string; localService: boolean; default?: boolean }
export function pickVoice(voices: VoiceInfo[], lang: string, preferred = ""): VoiceInfo | null {
  const base = lang.slice(0, 2).toLowerCase();
  const inLang = voices.filter((v) => v.lang.toLowerCase().replace("_", "-").startsWith(base));
  if (!inLang.length) return null;
  const byName = inLang.find((v) => v.name === preferred);
  if (byName) return byName;
  const exact = inLang.filter((v) => v.lang.toLowerCase().replace("_", "-") === lang.toLowerCase());
  const pool = exact.length ? exact : inLang;
  return pool.find((v) => v.localService) ?? pool.find((v) => v.default) ?? pool[0];
}

// ---- the person's own preferences, on the device ----

export interface VoicePrefs {
  /** read the answers aloud (default on) */
  speak: boolean;
  /** the name of the browser's voice, "" = the best one for the language */
  voice: string;
  /** language of the recognition; "" = the language of the app */
  lang: "" | Lang;
  /** show the hint «Mantén pulsado… / Toca el micrófono» */
  hint: boolean;
  /** use the platform's voice (a speech provider chosen by the company) when the company allows it */
  platformVoice: boolean;
}
export const DEFAULT_VOICE_PREFS: VoicePrefs = { speak: true, voice: "", lang: "", hint: true, platformVoice: false };

export function normalizeVoicePrefs(raw: unknown): VoicePrefs {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const lang = r.lang === "es" || r.lang === "en" || r.lang === "pt" ? r.lang : "";
  return {
    speak: typeof r.speak === "boolean" ? r.speak : DEFAULT_VOICE_PREFS.speak,
    voice: typeof r.voice === "string" ? r.voice.slice(0, 120) : "",
    lang,
    hint: typeof r.hint === "boolean" ? r.hint : DEFAULT_VOICE_PREFS.hint,
    platformVoice: typeof r.platformVoice === "boolean" ? r.platformVoice : DEFAULT_VOICE_PREFS.platformVoice,
  };
}

// ---- orb state ----

export type OrbState = "idle" | "listening" | "thinking" | "speaking" | "acting";

/** The next state of the voice mode from what just happened. */
export function nextOrb(s: OrbState, ev: "heard" | "silence" | "sent" | "answered" | "spoken" | "interrupted" | "planRunning" | "planDone" | "error"): OrbState {
  switch (ev) {
    case "heard": return "listening";
    case "silence": return s === "listening" ? "idle" : s;
    case "sent": return "thinking";
    case "planRunning": return "acting";
    case "planDone": return "idle";
    case "answered": return "speaking";
    case "spoken": return "idle";
    case "interrupted": return "listening";
    case "error": return "idle";
  }
}

/** The voice button exists only when the company allows voice AND some way to listen exists (the browser's recognition or the
 *  platform's transcription). */
export function voiceAvailable(mode: { enabled: boolean; dictation: { device: boolean; server: boolean } } | null, browserRecognition: boolean): boolean {
  if (!mode || !mode.enabled) return false;
  return (mode.dictation.device && browserRecognition) || mode.dictation.server;
}

/** Is what the microphone heard just the voice of the device itself (the answer being read aloud)? A person who talks over the
 *  answer to interrupt it says something that is NOT in the text being spoken. */
export function isEcho(heard: string, spoken: string): boolean {
  const words = (x: string) => fold(x).split(" ").filter((w) => w.length > 2);
  const h = words(heard);
  if (h.length === 0) return true;
  const s = new Set(words(spoken));
  const inside = h.filter((w) => s.has(w)).length;
  return inside / h.length >= 0.6;
}
