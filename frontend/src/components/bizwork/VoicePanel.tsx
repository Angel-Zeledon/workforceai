"use client";
import { useEffect, useState } from "react";
import { trOr, trOrKey, useT } from "@/lib/i18n";
import { argVars, codeKey } from "@/lib/serverText";
import { bizworkApi, type ChannelTone, type Voice, type VoiceScore } from "@/lib/bizworkApi";
import { splitLines, voiceArgs, voiceCode } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Field, inputCls, PanelHead, Pill, useAction, useLoad } from "./shared";

const CHANNELS = ["email", "linkedin", "redes", "prensa", "interno"] as const;
const lines = (a?: string[]) => (a ?? []).join("\n");
const pairs = (s: string) => splitLines(s).map((l) => { const [text, fix] = l.split("=>").map((x) => x.trim()); return { text, fix: fix || undefined }; });
const unpairs = (a?: { text: string; fix?: string }[]) => (a ?? []).map((x) => (x.fix ? `${x.text} => ${x.fix}` : x.text)).join("\n");

/** «Voz de marca»: how the department talks, written once; the «prueba de voz» scores any draft against it and says why. */
export function VoicePanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => bizworkApi.voice(officeId), [officeId]);
  const act = useAction();
  const test = useAction();
  const [f, setF] = useState({ traits: "", good: "", bad: "", banned: "", required: "" });
  const [tones, setTones] = useState<Record<string, ChannelTone>>({});
  const [saved, setSaved] = useState(false);
  const [draft, setDraft] = useState("");
  const [channel, setChannel] = useState<string>("email");
  const [score, setScore] = useState<VoiceScore | null>(null);

  useEffect(() => {
    const v: Voice | null | undefined = data?.voice;
    setF({ traits: lines(v?.traits), good: v?.good?.map((x) => x.text).join("\n") ?? "", bad: unpairs(v?.bad), banned: lines(v?.banned), required: v?.required?.map((r) => r.term).join("\n") ?? "" });
    setTones(v?.channels ?? {});
  }, [data]);

  const tone = tones[channel] ?? { allow_emoji: false };
  const setTone = (p: Partial<ChannelTone>) => setTones({ ...tones, [channel]: { ...tone, ...p } });
  const save = () => act.run(async () => {
    await bizworkApi.saveVoice({
      office_id: officeId, traits: splitLines(f.traits), good: splitLines(f.good).map((text) => ({ text })), bad: pairs(f.bad),
      banned: splitLines(f.banned), required: splitLines(f.required).map((term) => ({ term })), channels: tones,
    });
    setSaved(true); reload();
  });
  const run = () => test.run(async () => setScore(await bizworkApi.voiceTest({ office_id: officeId, channel, text: draft })));

  return (
    <div className="grid gap-6" data-testid="bz-voice">
      <section>
        <PanelHead title={t("bz.voice.test.title")} hint={t("bz.voice.test.hint")} />
        <Card className="grid gap-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <Field label={t("bz.channel")}>
              <select value={channel} onChange={(e) => { setChannel(e.target.value); setScore(null); }} className={inputCls}>{CHANNELS.map((c) => <option key={c} value={c}>{t(`bz.ch.${c}`)}</option>)}</select>
            </Field>
          </div>
          <textarea data-testid="bz-voice-draft" rows={5} value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={t("bz.voice.test.ph")} className={inputCls} />
          <div><button type="button" data-testid="bz-voice-run" disabled={!draft.trim() || test.busy} onClick={run} className={btnPrimary}>{t("bz.voice.test.run")}</button></div>
          <ErrorNote err={test.err} />
          {score && (
            <div data-testid="bz-voice-score" className="grid gap-1.5">
              <p className="text-[15px] font-semibold text-ink">{t("bz.voice.score", { n: score.score })} <Pill tone={score.passed ? "ok" : "bad"}>{t(score.passed ? "bz.voice.pass" : "bz.voice.fail")}</Pill></p>
              {score.checks.filter((c) => !c.pass).map((c, i) => (
                <p key={i} className="rounded-lg border border-line bg-panel2 px-3 py-1.5 text-[12.5px] text-ink2">−{c.penalty} · {trOrKey(codeKey("bz.voice.c.", voiceCode(c)), "bz.voice.c.other", argVars(voiceArgs(c, (ch) => trOr(`bz.ch.${ch}`, ch))))}{c.fix ? ` ${c.fix}` : ""}</p>
              ))}
              {score.checks.every((c) => c.pass) && <p className="text-[12.5px] text-mute">{t("bz.voice.allgood")}</p>}
            </div>
          )}
        </Card>
      </section>

      <section>
        <PanelHead title={t("bz.voice.title")} help="brandVoice" hint={t("bz.voice.hint")} actions={data?.voice ? <Pill tone="info">{t("bz.voice.version", { n: data.voice.version })}</Pill> : undefined} />
        <ErrorNote err={err} onRetry={reload} />
        {!data && !err && <Loading rows={3} />}
        {data && (
          <Card className="grid gap-3" testid="bz-voice-form">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={t("bz.voice.traits")} hint={t("bz.perLine")}><textarea rows={3} value={f.traits} onChange={(e) => setF({ ...f, traits: e.target.value })} placeholder={t("bz.voice.traits.ph")} className={inputCls} /></Field>
              <Field label={t("bz.voice.banned")} hint={t("bz.perLine")}><textarea rows={3} value={f.banned} onChange={(e) => setF({ ...f, banned: e.target.value })} className={inputCls} /></Field>
              <Field label={t("bz.voice.good")} hint={t("bz.perLine")}><textarea rows={4} value={f.good} onChange={(e) => setF({ ...f, good: e.target.value })} className={inputCls} /></Field>
              <Field label={t("bz.voice.bad")} hint={t("bz.voice.badHint")}><textarea rows={4} value={f.bad} onChange={(e) => setF({ ...f, bad: e.target.value })} className={inputCls} /></Field>
              <Field label={t("bz.voice.required")} hint={t("bz.voice.requiredHint")}><textarea rows={3} value={f.required} onChange={(e) => setF({ ...f, required: e.target.value })} className={inputCls} /></Field>
            </div>
            <div className="rounded-lg border border-line p-3">
              <p className="mb-2 text-[12.5px] font-semibold text-ink2">{t("bz.voice.tone", { channel: t(`bz.ch.${channel}`) })}</p>
              <div className="grid gap-2.5 sm:grid-cols-4">
                <Field label={t("bz.voice.formality")}>
                  <select value={tone.formality ?? ""} onChange={(e) => setTone({ formality: e.target.value })} className={inputCls}>
                    <option value="">{t("bz.voice.formality.any")}</option><option value="tu">{t("bz.voice.formality.tu")}</option><option value="usted">{t("bz.voice.formality.usted")}</option>
                  </select>
                </Field>
                <Field label={t("bz.voice.maxWords")}><input type="number" min={0} value={tone.max_words ?? ""} onChange={(e) => setTone({ max_words: Number(e.target.value) || undefined })} className={inputCls} /></Field>
                <Field label={t("bz.voice.maxExcl")}><input type="number" min={0} value={tone.max_exclamations ?? ""} onChange={(e) => setTone({ max_exclamations: Number(e.target.value) || undefined })} className={inputCls} /></Field>
                <label className="flex items-end gap-2 pb-2 text-[12.5px] font-semibold text-ink2"><input type="checkbox" checked={tone.allow_emoji} onChange={(e) => setTone({ allow_emoji: e.target.checked })} />{t("bz.voice.emoji")}</label>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button type="button" data-testid="bz-voice-save" className={btnPrimary} disabled={act.busy} onClick={save}>{t("bz.save")}</button>
              {saved && <span className="text-[12.5px] text-emerald-700">{t("bz.saved")}</span>}
              {data.voice && <button type="button" className={btnGhost} onClick={reload}>{t("bz.revert")}</button>}
            </div>
            <ErrorNote err={act.err} />
          </Card>
        )}
      </section>
    </div>
  );
}
