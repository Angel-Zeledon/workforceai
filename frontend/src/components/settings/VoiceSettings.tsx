"use client";
import { useEffect, useState } from "react";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useT } from "@/lib/i18n";
import { assistApi } from "@/lib/uiActions/api";
import { useVoiceMode } from "@/lib/voiceMode";
import { browserVoices, cancelSpeech, speak } from "@/lib/voiceIO";
import { langTag, pickVoice } from "@/lib/voiceModeLogic";

const card = "rounded-xl border border-line bg-panel p-4";
const sel = "h-10 rounded-[10px] border border-line bg-panel px-2.5 text-[13px] text-ink outline-none focus:border-accent";

function Switch({ on, onChange, label, hint, disabled, testId }: { on: boolean; onChange: (v: boolean) => void; label: string; hint?: string; disabled?: boolean; testId?: string }) {
  return (
    <label className={`flex items-start gap-3 py-2 ${disabled ? "opacity-60" : ""}`}>
      <input type="checkbox" role="switch" data-testid={testId} className="mt-1 h-4 w-4 shrink-0 accent-[#0A66C2]" checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="min-w-0"><span className="block text-[13.5px] font-medium text-ink">{label}</span>{hint && <span className="mt-0.5 block text-[12.5px] leading-snug text-mute">{hint}</span>}</span>
    </label>
  );
}

/** Ajustes › Voz y asistente: what the company allows (platform administration or compliance) and what each person prefers on this
 *  device (read answers aloud, language, voice, tips). No audio is ever stored. */
export function VoiceSettings() {
  const { t, locale } = useT();
  const info = useVoiceMode((s) => s.info);
  const prefs = useVoiceMode((s) => s.prefs);
  const load = useVoiceMode((s) => s.load);
  const setPrefs = useVoiceMode((s) => s.setPrefs);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [voices, setVoices] = useState(browserVoices());
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (typeof speechSynthesis === "undefined") return;
    const on = () => setVoices(browserVoices());
    speechSynthesis.addEventListener?.("voiceschanged", on);
    return () => speechSynthesis.removeEventListener?.("voiceschanged", on);
  }, []);
  const lang = prefs.lang || (locale as string);
  const forLang = voices.filter((v) => v.lang.toLowerCase().startsWith(lang.slice(0, 2)));
  const can = !!info?.can_change;
  const s = info?.settings;

  async function save(next: { enabled: boolean; ui_control: boolean; server_speech: boolean }) {
    setBusy(true); setMsg("");
    try { await assistApi.saveSettings(next); await load(); setMsg(t("vs.saved")); } catch { setMsg(t("vs.saveErr")); } finally { setBusy(false); }
  }

  return (
    <div className="mx-auto grid max-w-[680px] gap-4 p-4" data-testid="voice-settings">
      <section className={card}>
        <h3 className="flex items-center text-[14px] font-semibold text-ink">{t("vs.company")}<ConceptHelp id="voiceMode" className="ml-1.5" /></h3>
        {s ? (
          <>
            <Switch testId="vs-enabled" on={s.enabled} disabled={!can || busy} label={t("vs.enabled")} hint={t("vs.enabledHint")} onChange={(v) => save({ ...s, enabled: v })} />
            <Switch testId="vs-ui" on={s.ui_control} disabled={!can || busy || !s.enabled} label={t("vs.uiControl")} hint={t("vs.uiControlHint")} onChange={(v) => save({ ...s, ui_control: v })} />
            <Switch testId="vs-server" on={s.server_speech} disabled={!can || busy || !s.enabled} label={t("vs.serverSpeech")} hint={t("vs.serverSpeechHint")} onChange={(v) => save({ ...s, server_speech: v })} />
            {!can && <p className="mt-2 text-[12.5px] text-mute">{t("vs.onlyAdmins")}</p>}
          </>
        ) : <p className="text-[13px] text-mute">{t("vs.off")}</p>}
        {msg && <p role="status" className="mt-2 text-[12.5px] text-ink2">{msg}</p>}
      </section>

      <section className={card}>
        <h3 className="flex items-center text-[14px] font-semibold text-ink">{t("vs.me")}<ConceptHelp id="uiAssist" className="ml-1.5" /></h3>
        {info && !info.enabled && <p className="mt-1 text-[12.5px] text-mute">{t("vs.off")}</p>}
        <Switch testId="vs-speak" on={prefs.speak} label={t("vs.speak")} onChange={(v) => setPrefs({ speak: v })} />
        <Switch testId="vs-hint" on={prefs.hint} label={t("vs.hint")} onChange={(v) => setPrefs({ hint: v })} />
        {info?.speak.server && <Switch testId="vs-platform" on={prefs.platformVoice} label={t("vs.platformVoice")} onChange={(v) => setPrefs({ platformVoice: v })} />}
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          <label className="grid gap-1 text-[12.5px] font-medium text-ink2">{t("vs.lang")}
            <select className={sel} value={prefs.lang} onChange={(e) => setPrefs({ lang: e.target.value as "" | "es" | "en" | "pt" })}>
              <option value="">{t("vs.langAuto")}</option><option value="es">Español</option><option value="en">English</option><option value="pt">Português</option>
            </select>
          </label>
          <label className="grid gap-1 text-[12.5px] font-medium text-ink2">{t("vs.voice")}
            <select className={sel} value={prefs.voice} onChange={(e) => setPrefs({ voice: e.target.value })}>
              <option value="">{t("vs.voiceAuto")}</option>
              {forLang.map((v) => <option key={v.name} value={v.name}>{v.name}</option>)}
            </select>
          </label>
        </div>
        <div className="mt-3">
          <button type="button" data-testid="vs-try" className="h-10 rounded-[10px] border border-line px-3 text-[13px] font-semibold text-ink2 transition hover:bg-panel2"
            onClick={() => { cancelSpeech(); void speak(t("vs.sample"), { lang, voice: pickVoice(voices, langTag(lang), prefs.voice)?.name ?? "", office: "general" }); }}>{t("vs.try")}</button>
        </div>
        <p className="mt-3 text-[12.5px] text-mute">{t("vs.privacy")}</p>
      </section>
    </div>
  );
}
