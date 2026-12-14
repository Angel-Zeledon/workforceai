"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { useHome } from "@/lib/home";
import { entryApi } from "@/lib/entryApi";
import { convForThread } from "@/lib/chatsLogic";
import { chooseDictation, detectOnDevice } from "@/lib/automationLogic";
import { sendChat } from "../chat/ChatThread";
import { AnswerFoot } from "../simple/AnswerFoot";
import { useVoiceMode } from "@/lib/voiceMode";
import { cancelSpeech, hasBrowserRecognition, listen, speak, type Listener } from "@/lib/voiceIO";
import { answerYesNo, isEcho, langTag, localIntent, nextOrb, spokenSummary, type OrbState } from "@/lib/voiceModeLogic";
import { answerPending, handleUtterance, problemKey, undoFills, useAssist } from "@/lib/uiActions/assistant";
import type { ChatMessage } from "@/lib/types";
import { Orb } from "./Orb";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Talks to the agent that fits (the same single entry as the chat) and waits for its answer. */
async function askViaChat(text: string): Promise<{ agent: string; msg: ChatMessage } | "none" | "timeout"> {
  let agent = useHome.getState().home?.agent_id ?? "";
  try {
    const r = await entryApi.route({ text, pinned: "", current: agent, choice: "" });
    if (r.action === "send") agent = r.agent;
    else if (r.action === "none" && !agent) return "none";
  } catch { /* one agent: the person's own */ }
  const conv = agent ? convForThread(agent) : "office";
  const before = (useStore.getState().chat[conv] ?? []).length;
  await sendChat(conv, text);
  const t0 = Date.now();
  let seenAt = 0;
  while (Date.now() - t0 < 120000) {
    await sleep(350);
    const st = useStore.getState();
    const fresh = (st.chat[conv] ?? []).slice(before).filter((m) => m.from !== "user" && m.kind !== "system" && m.text?.trim());
    const typing = Object.keys(st.typing[conv] ?? {}).length > 0;
    if (fresh.length) {
      if (!seenAt) seenAt = Date.now();
      if (!typing && Date.now() - seenAt > 1200) return { agent, msg: fresh[fresh.length - 1] };
    }
  }
  return "timeout";
}

/** The full-screen voice mode (docs: like ChatGPT/Siri voice): orb, live transcript, the answer spoken and shown, interrupt by tap
 *  or by talking over it, «Terminar». */
export function VoiceMode() {
  const { t, locale } = useT();
  const open = useVoiceMode((s) => s.open);
  const info = useVoiceMode((s) => s.info);
  const prefs = useVoiceMode((s) => s.prefs);
  const setOpen = useVoiceMode((s) => s.setOpen);
  const pending = useAssist((s) => s.pending);
  const [orb, setOrb] = useState<OrbState>("idle");
  const [heard, setHeard] = useState("");
  const [youSaid, setYouSaid] = useState("");
  const [line, setLine] = useState(""); // what the assistant says (short)
  const [answer, setAnswer] = useState<{ agent: string; msg: ChatMessage } | null>(null);
  const [typed, setTyped] = useState("");
  const [note, setNote] = useState("");
  const [onDevice, setOnDevice] = useState(false);
  const live = useRef<Listener | null>(null);
  const alive = useRef(false);
  const lastSpoken = useRef("");
  const empties = useRef(0);
  const busy = useRef(false);
  const lang = prefs.lang || (locale as string);
  const mode = chooseDictation(onDevice && hasBrowserRecognition(), info?.dictation ?? null);
  const office = "general";

  useEffect(() => { if (open) detectOnDevice(langTag(lang)).then(setOnDevice); }, [open, lang]);

  const say = useCallback(async (text: string, more = false) => {
    setLine(text);
    lastSpoken.current = text;
    if (!prefs.speak || !text) return;
    setOrb((o) => nextOrb(o, "answered"));
    await speak(more ? `${text} ${t("vm.moreOnScreen")}` : text, { lang, voice: prefs.voice, platform: prefs.platformVoice && !!info?.speak.server, office });
  }, [prefs.speak, prefs.voice, prefs.platformVoice, info?.speak.server, lang, t]);

  const stopListening = () => { live.current?.stop(); live.current = null; };

  const startListening = useCallback(() => {
    if (!alive.current) return;
    stopListening();
    if (mode === "blocked") { setNote(t("vm.noMic")); setOrb("idle"); return; }
    setHeard(""); setNote(""); setOrb((o) => nextOrb(o, "heard"));
    live.current = listen({
      mode, lang, office,
      onInterim: setHeard,
      onFinal: (txt) => { void process(txt); },
      onError: (k) => {
        if (k === "denied") { setNote(t("vm.noMic")); setOrb("idle"); return; }
        if (k === "empty") { empties.current += 1; if (empties.current >= 2) { setOrb("idle"); return; } if (alive.current && !busy.current) setTimeout(startListening, 250); return; }
        setNote(t("vm.err")); setOrb("idle");
      },
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, lang, t]);

  async function afterTurn() {
    if (!alive.current) return;
    setOrb("idle");
    empties.current = 0;
    startListening();
  }

  async function process(text: string) {
    if (useAssist.getState().pending) { // a question waits for a yes or a no: this is its answer (the plan that asked is still running)
      stopListening(); cancelSpeech(); setYouSaid(text); setHeard("");
      const a = answerYesNo(text);
      if (a) answerPending(a === "yes");
      else { await say(t("vm.askAgain")); if (alive.current && useAssist.getState().pending) startListening(); }
      return;
    }
    if (busy.current) return;
    busy.current = true;
    stopListening(); cancelSpeech();
    setYouSaid(text); setHeard(""); setOrb((o) => nextOrb(o, "sent")); setAnswer(null); setNote("");
    try {
      const li = localIntent(text);
      if (li === "finish") { end(); return; }
      if (li === "stop") { setOrb("idle"); return; }
      if (li === "repeat") { await say(lastSpoken.current); return; }
      if (li === "undo") { await say(undoFills() > 0 ? t("vm.undone") : t("vm.nothingToUndo")); return; }
      if (info?.ui_control) {
        setOrb((o) => nextOrb(o, "planRunning"));
        const out = await handleUtterance(text, "voice", { locale: lang });
        if (out.kind === "done") {
          setOrb((o) => nextOrb(o, "planDone"));
          const parts = [...out.said];
          if (out.declined) parts.push(t("vm.declined"));
          else if (out.problem) parts.push(t(problemKey(out.problem)));
          else if (out.filled > 0 && !out.ran) parts.push(t("vm.previewed", { n: out.filled }));
          if (parts.length) await say(parts.join(" "));
          return;
        }
      }
      // an information question: the chat answers it, with its sources and «Ver traza»
      setOrb("thinking");
      const r = await askViaChat(text);
      if (r === "none") { await say(t("vm.noAgent")); return; }
      if (r === "timeout") { await say(t("vm.waiting")); return; }
      setAnswer(r);
      const { spoken, more } = spokenSummary(r.msg.text);
      setLine("");
      await say(spoken, more);
    } catch {
      setNote(t("vm.err")); setOrb("idle");
    } finally {
      busy.current = false;
      if (alive.current && !useAssist.getState().pending) await afterTurn();
    }
  }

  function end() { alive.current = false; stopListening(); cancelSpeech(); setOrb("idle"); setOpen(false); }

  // opening and closing
  useEffect(() => {
    if (!open) return;
    alive.current = true; empties.current = 0; busy.current = false;
    setYouSaid(""); setHeard(""); setLine(""); setAnswer(null); setNote(""); setOrb("idle");
    const id = setTimeout(() => startListening(), 350);
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") end(); };
    window.addEventListener("keydown", esc);
    return () => { clearTimeout(id); window.removeEventListener("keydown", esc); alive.current = false; stopListening(); cancelSpeech(); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // the assistant asks «¿Lo confirmas?» aloud and listens for the answer
  useEffect(() => {
    if (!open || !pending) return;
    let cancelled = false;
    (async () => {
      stopListening();
      await say(`${pending.text} ${pending.label}`.trim());
      if (!cancelled && alive.current && useAssist.getState().pending) startListening();
    })();
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pending, open]);

  // talking over the answer interrupts it (device recognition only; the device's own voice is filtered out)
  useEffect(() => {
    if (!open || orb !== "speaking" || mode !== "device") return;
    const l = listen({ mode: "device", lang, office, onFinal: (txt) => { if (!isEcho(txt, lastSpoken.current)) { cancelSpeech(); void process(txt); } }, onError: () => {} });
    return () => l.stop();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orb, open, mode]);

  if (!open) return null;

  const tap = () => {
    if (orb === "speaking") { cancelSpeech(); startListening(); return; }
    if (orb === "listening") { stopListening(); setOrb("idle"); return; }
    if (orb === "idle") { empties.current = 0; startListening(); }
  };
  const submitTyped = () => { const v = typed.trim(); if (!v) return; setTyped(""); void process(v); };
  const status = orb === "listening" ? t("vm.listening") : orb === "thinking" ? t("vm.thinking") : orb === "speaking" ? t("vm.speaking") : orb === "acting" ? t("vm.acting") : t("vm.idle");

  return (
    <div role="dialog" aria-modal="true" aria-label={t("vm.title")} data-testid="voice-mode" className="fixed inset-0 z-[90] flex flex-col bg-white pb-[env(safe-area-inset-bottom)] pt-[env(safe-area-inset-top)]">
      <div className="flex min-h-0 flex-1 flex-col items-center overflow-y-auto px-5 pt-6">
        <button type="button" onClick={tap} aria-label={status} data-testid="voice-orb" className="mt-4 shrink-0 rounded-full focus:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          <Orb state={orb} />
        </button>
        <p role="status" aria-live="polite" className="mt-3 text-[14px] font-medium text-ink2" data-testid="voice-status">{status}</p>
        <div className="mt-4 w-full max-w-[560px] space-y-3 text-center">
          {(heard || youSaid) && <p className="text-[16px] text-ink" data-testid="voice-heard">{heard || youSaid}</p>}
          {line && !answer && <p className="text-[15px] text-ink2" data-testid="voice-line">{line}</p>}
          {note && <p className="text-[13px] text-mute" role="alert" data-testid="voice-note">{note}</p>}
          {!youSaid && !heard && !note && prefs.hint && <p className="text-[13px] text-mute">{t("vm.hint")}</p>}
        </div>
        {answer && (
          <div className="mt-4 w-full max-w-[560px] rounded-[10px] border border-line bg-panel p-4 text-left" data-testid="voice-answer">
            <p className="whitespace-pre-wrap text-[14px] leading-relaxed text-ink">{answer.msg.text}</p>
            <AnswerFoot agentId={answer.agent} m={answer.msg} roster={[]} />
          </div>
        )}
      </div>
      <div className="shrink-0 border-t border-line bg-white px-4 py-3">
        <div className="mx-auto flex w-full max-w-[560px] items-center gap-2">
          <input value={typed} onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") submitTyped(); }} placeholder={t("vm.type")} aria-label={t("vm.type")} data-testid="voice-typed"
            className="h-11 min-w-0 flex-1 rounded-[10px] border border-line bg-panel2 px-3 text-[14px] text-ink outline-none focus:border-accent" />
          <button type="button" onClick={submitTyped} disabled={!typed.trim()} className="h-11 rounded-[10px] border border-line px-3 text-[13px] font-semibold text-ink2 transition hover:bg-panel2 disabled:opacity-40">{t("vm.send")}</button>
          <button type="button" onClick={end} data-testid="voice-end" className="h-11 rounded-[10px] bg-accent px-4 text-[13px] font-semibold text-white transition hover:bg-accent-hover">{t("vm.end")}</button>
        </div>
      </div>
    </div>
  );
}
