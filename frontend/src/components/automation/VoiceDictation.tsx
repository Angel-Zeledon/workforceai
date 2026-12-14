"use client";
import { useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { voiceApi } from "@/lib/automationApi";
import { chooseDictation, detectOnDevice, pickAudioMime, voiceReasonKey, type VoiceDecision } from "@/lib/automationLogic";

// Microphone of the message box. Three ways, in this order:
//   1. the browser's own recognition, ONLY when it says it runs on this computer (nothing leaves it);
//   2. the platform's transcription, ONLY when the department's data rules allow it (zero retention, region);
//   3. otherwise the button stays off and says why, in plain words.
// No audio is stored: it is recorded in memory, sent once and dropped. Self-contained: <VoiceDictation office onText />.

const MicIcon = () => (
  <svg width={16} height={16} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
  </svg>
);

export function VoiceDictation({ office, lang = "es-MX", onText }: { office: string; lang?: string; onText: (text: string) => void }) {
  const { t } = useT();
  const [decision, setDecision] = useState<VoiceDecision | null>(null);
  const [onDevice, setOnDevice] = useState<boolean | null>(null);
  const [listening, setListening] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const rec = useRef<{ stop: () => void } | null>(null);

  useEffect(() => {
    let live = true;
    detectOnDevice(lang).then((v) => live && setOnDevice(v));
    voiceApi.policy(office).then((d) => live && setDecision(d)).catch(() => live && setDecision({ device: true, server: false, reason: "policy_unavailable" }));
    return () => { live = false; };
  }, [office, lang]);

  const mode = onDevice === null || decision === null ? "blocked" : chooseDictation(onDevice, decision);
  const why = mode === "blocked" ? t(voiceReasonKey(decision?.reason)) : "";

  async function startDevice() {
    const w = window as unknown as { SpeechRecognition?: any; webkitSpeechRecognition?: any };
    const SR = w.SpeechRecognition ?? w.webkitSpeechRecognition;
    const r = new SR();
    r.lang = lang; r.processLocally = true; r.interimResults = false; r.continuous = false;
    r.onresult = (e: any) => { const txt = Array.from(e.results as ArrayLike<any>).map((x) => x[0]?.transcript ?? "").join(" ").trim(); if (txt) onText(txt); };
    r.onend = () => setListening(false);
    r.onerror = () => { setListening(false); setNote(t("auto.voice.err")); };
    rec.current = r; setListening(true); r.start();
  }

  async function startServer() {
    const mime = pickAudioMime((m) => typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(m));
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mr = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    const chunks: Blob[] = [];
    mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    mr.onstop = async () => {
      stream.getTracks().forEach((x) => x.stop());
      setListening(false); setBusy(true);
      try { const txt = await voiceApi.transcribe(new Blob(chunks, { type: mr.mimeType || "audio/webm" }), office, lang.slice(0, 2)); if (txt) onText(txt); else setNote(t("auto.voice.empty")); }
      catch (e) { setNote(errorText(e, { fallbackKey: "auto.voice.err" })); }
      finally { chunks.length = 0; setBusy(false); } // the audio is dropped here, whatever happened
    };
    rec.current = mr; setListening(true); mr.start();
  }

  async function toggle() {
    setNote("");
    if (listening) { rec.current?.stop(); return; }
    try { if (mode === "device") await startDevice(); else if (mode === "server") await startServer(); }
    catch { setListening(false); setNote(t("auto.voice.denied")); }
  }

  const disabled = mode === "blocked" || busy;
  return (
    <span className="relative inline-flex flex-col">
      <button type="button" onClick={toggle} disabled={disabled} aria-pressed={listening} data-testid="voice-button"
        aria-label={listening ? t("auto.voice.stop") : t("auto.voice.start")} title={mode === "blocked" ? why : listening ? t("auto.voice.stop") : t(mode === "device" ? "auto.voice.onDevice" : "auto.voice.viaPlatform")}
        className={`inline-flex h-8 w-8 items-center justify-center rounded-md border border-line-strong ${listening ? "bg-accent text-white" : "bg-panel text-ink2 hover:text-ink"} disabled:opacity-50`}>
        <MicIcon />
      </button>
      {(mode === "blocked" && decision) && <span role="note" className="mt-1 max-w-[260px] text-[11.5px] text-ink2" data-testid="voice-why">{why}</span>}
      {busy && <span className="mt-1 text-[11.5px] text-ink2">{t("auto.voice.working")}</span>}
      {note && <span role="alert" className="mt-1 max-w-[260px] text-[11.5px] text-danger">{note}</span>}
    </span>
  );
}

/** The microphone wired to the message box of the simple chat: the dictated text is appended to what is already there, and
 *  the person still reads it and sends it. */
export function DictationButton({ office = "general" }: { office?: string }) {
  const append = (text: string) => {
    const box = document.querySelector<HTMLTextAreaElement>('[data-testid="simple-input"]');
    if (!box) return;
    const next = `${box.value}${box.value && !/\s$/.test(box.value) ? " " : ""}${text}`;
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set?.call(box, next);
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
  };
  return <VoiceDictation office={office} onText={append} />;
}
