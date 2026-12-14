"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { fmtDateTime } from "@/lib/i18n";
import { bizworkApi, type CommentsReport, type LabelPolicy } from "@/lib/bizworkApi";
import { categoryKey, escalationKey } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad } from "./shared";

/** «Contenido con IA»: what was made with AI, when, by which agent and who reviewed it, plus the legend the company
 *  puts on it where the law asks (AI Act, art. 50). */
export function AiRegisterPanel({ canConfigure }: { canConfigure: boolean }) {
  const { t } = useT();
  const reg = useLoad(() => bizworkApi.aiRegister());
  const pol = useLoad(() => bizworkApi.aiPolicy());
  const act = useAction();
  const [policy, setPolicy] = useState<LabelPolicy | null>(null);
  const [saved, setSaved] = useState(false);
  useEffect(() => { if (pol.data) setPolicy(pol.data); }, [pol.data]);

  const save = () => policy && act.run(async () => { setPolicy(await bizworkApi.saveAiPolicy(policy)); setSaved(true); });
  const review = (id: string) => act.run(async () => { await bizworkApi.reviewAi(id); reg.reload(); });
  const entries = reg.data?.entries ?? [];

  return (
    <div className="grid gap-6" data-testid="bz-ai">
      <section>
        <PanelHead title={t("bz.ai.title")} hint={t("bz.ai.hint")} />
        <ErrorNote err={reg.err} onRetry={reg.reload} />
        {!reg.data && !reg.err && <Loading rows={3} />}
        {reg.data && entries.length === 0 && <Empty>{t("bz.ai.empty")}</Empty>}
        <ul className="grid gap-2">
          {entries.map((e) => (
            <li key={e.id}>
              <Card testid="bz-ai-entry" className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="text-[13.5px] font-medium text-ink">{e.what}</p>
                  <p className="text-[12px] text-mute">{fmtDateTime(e.generated_at)}{e.agent_id ? ` · ${t("bz.ai.agent", { agent: e.agent_id })}` : ""}{e.channel ? ` · ${t(`bz.ch.${e.channel}`)}` : ""}</p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {e.label_due && <Pill tone={e.label_applied ? "ok" : "warn"}>{t(e.label_applied ? "bz.ai.labelOn" : "bz.ai.labelDue")}</Pill>}
                  {e.reviewed_by ? <Pill tone="ok">{t("bz.ai.reviewed")}</Pill> : <button type="button" className={btnGhost} disabled={act.busy} onClick={() => review(e.id)}>{t("bz.ai.markReviewed")}</button>}
                </div>
              </Card>
            </li>
          ))}
        </ul>
        <ErrorNote err={act.err} className="mt-2" />
      </section>

      {canConfigure && policy && (
        <section>
          <PanelHead title={t("bz.ai.policy.title")} hint={t("bz.ai.policy.hint")} />
          <Card className="grid gap-2.5" testid="bz-ai-policy">
            <Field label={t("bz.ai.policy.mode")}>
              <select value={policy.mode} onChange={(e) => setPolicy({ ...policy, mode: e.target.value as LabelPolicy["mode"] })} className={inputCls}>
                <option value="markets">{t("bz.ai.policy.markets")}</option><option value="always">{t("bz.ai.policy.always")}</option><option value="never">{t("bz.ai.policy.never")}</option>
              </select>
            </Field>
            {(["es", "en", "pt"] as const).map((l) => (
              <Field key={l} label={t(`bz.ai.policy.text.${l}`)}><input value={policy.text[l] ?? ""} onChange={(e) => setPolicy({ ...policy, text: { ...policy.text, [l]: e.target.value } })} className={inputCls} /></Field>
            ))}
            <div className="flex items-center gap-2"><button type="button" className={btnPrimary} disabled={act.busy} onClick={save}>{t("bz.save")}</button>{saved && <span className="text-[12.5px] text-emerald-700">{t("bz.saved")}</span>}</div>
          </Card>
        </section>
      )}
    </div>
  );
}

/** «Comentarios y menciones»: pastes the comments of a post; the ones that touch a legal or reputation risk say who must
 *  answer them (Legal or the spokesperson) and none of those is answered automatically. */
export function CommentsPanel() {
  const { t } = useT();
  const [text, setText] = useState("");
  const [rep, setRep] = useState<CommentsReport | null>(null);
  const act = useAction();
  const run = () => act.run(async () => setRep(await bizworkApi.classifyComments(text)));
  return (
    <div className="grid gap-3" data-testid="bz-comments">
      <PanelHead title={t("bz.cm.title")} hint={t("bz.cm.hint")} />
      <Card className="grid gap-2.5">
        <textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} placeholder={t("bz.cm.ph")} className={inputCls} data-testid="bz-cm-text" />
        <div><button type="button" className={btnPrimary} disabled={!text.trim() || act.busy} onClick={run} data-testid="bz-cm-run">{t("bz.cm.run")}</button></div>
        <ErrorNote err={act.err} />
      </Card>
      {rep && (
        <div className="grid gap-2" data-testid="bz-cm-result">
          <p className="text-[13px] font-semibold text-ink">{t("bz.cm.summary", { legal: rep.to_legal, vocero: rep.to_spokesperson })}</p>
          {rep.verdicts.map((v, i) => (
            <Card key={i} className="flex flex-wrap items-start justify-between gap-2">
              <p className="min-w-0 flex-1 text-[13px] text-ink">{v.text}</p>
              <div className="flex flex-wrap items-center gap-1.5">
                <Pill tone={v.escalate ? "bad" : "mute"}>{t(categoryKey(v.category))}</Pill>
                {escalationKey(v.escalate) && <Pill tone="warn">{t(escalationKey(v.escalate) as string)}</Pill>}
                {!v.may_reply && <Pill tone="info">{t("bz.cm.noReply")}</Pill>}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
