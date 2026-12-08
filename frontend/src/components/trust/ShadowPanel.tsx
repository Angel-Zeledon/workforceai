"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { describeError } from "@/lib/errors";
import { trustApi, type ShadowCase, type ShadowStatus } from "@/lib/trustApi";
import { canSendAnswer, shadowProgress, shadowStep } from "@/lib/promotionEvidence";

/**
 * Shadow mode: the agent proposes what it would do (nothing is sent), the person decides on their own FIRST and only then
 * sees the proposal and says whether they coincide. The agreement is the evidence for a promotion.
 */
export function ShadowPanel({ id, canAct, onChange }: { id: string; canAct: boolean; onChange: () => void }) {
  const { t } = useT();
  const [st, setSt] = useState<ShadowStatus | null>(null);
  const [cur, setCur] = useState<ShadowCase | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    try { setSt(await trustApi.shadow(id)); } catch { setSt(null); }
  }, [id]);
  useEffect(() => { setCur(null); setText(""); setErr(""); void load(); }, [load]);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(describeError(e).title); }
    setBusy(false);
    void load(); onChange();
  };
  const step = shadowStep(cur);
  const on = !!st?.mode?.enabled;
  const btn = "min-h-[36px] rounded-lg px-3 text-[12px] font-semibold disabled:opacity-50";
  if (!st) return null;
  const p = shadowProgress(st.evidence);

  return (
    <div data-testid="shadow-panel" className="mt-3 border-t border-line pt-3">
      <div className="text-[12px] font-semibold text-ink">{t("evidence.shadow.title")}</div>
      <p className="mt-0.5 text-[11px] text-ink2">{t("evidence.shadow.intro", { n: st.settings.shadow_tasks })}</p>
      {on && <p data-testid="shadow-progress" className="mt-1 text-[11.5px] text-ink2">{t(p.key, p.vars)}</p>}
      {st.evidence.hasty > 0 && <p className="text-[10.5px] text-mute">{t("evidence.shadow.hasty", { n: st.evidence.hasty })}</p>}

      {canAct && !on && (
        <button type="button" data-testid="shadow-start" disabled={busy} onClick={() => run(async () => { await trustApi.shadowStart(id); })}
          className={`${btn} mt-2 border border-line text-ink2`}>{t("evidence.shadow.start")}</button>
      )}
      {canAct && on && step === "idle" && (
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" data-testid="shadow-next" disabled={busy} onClick={() => run(async () => {
            const r = await trustApi.shadowNext(id);
            setCur(r.case); setText("");
            if (!r.case) setErr(t("evidence.shadow.none"));
          })} className={`${btn} bg-accent text-white`}>{t("evidence.shadow.next")}</button>
          <button type="button" disabled={busy} onClick={() => run(async () => { await trustApi.shadowStop(id); })} className={`${btn} border border-line text-ink2`}>{t("evidence.shadow.stop")}</button>
        </div>
      )}

      {cur && step === "write" && (
        <div className="mt-2 rounded-lg border border-line p-2">
          <div className="text-[11px] font-semibold text-ink2">{t("evidence.shadow.asked")}</div>
          <p className="whitespace-pre-wrap text-[11.5px] text-ink2">{cur.prompt}</p>
          <label className="mt-2 block text-[11px] font-semibold text-ink2">{t("evidence.shadow.yours")}
            <textarea data-testid="shadow-answer" value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={2000}
              className="mt-0.5 w-full rounded-lg border border-line bg-panel px-2 py-1.5 text-[12px] text-ink" /></label>
          <p className="text-[10.5px] text-mute">{t("evidence.shadow.blind")}</p>
          <button type="button" data-testid="shadow-send" disabled={busy || !canSendAnswer(text)}
            onClick={() => run(async () => { setCur(await trustApi.shadowAnswer(id, cur.id, text.trim())); })}
            className={`${btn} mt-1 bg-accent text-white`}>{t("evidence.shadow.send")}</button>
        </div>
      )}
      {cur && step === "compare" && (
        <div className="mt-2 rounded-lg border border-accent/40 bg-accent/5 p-2">
          <div className="text-[11px] font-semibold text-ink2">{t("evidence.shadow.agentProposed")}</div>
          <ul className="mt-0.5 text-[11.5px] text-ink2">
            {(cur.proposal ?? []).length === 0 ? <li>{t("evidence.shadow.noaction")}</li>
              : (cur.proposal ?? []).map((a, i) => <li key={i}>{a.tool} · {a.action}{a.recipients?.length ? ` → ${a.recipients.join(", ")}` : ""}</li>)}
          </ul>
          <p className="mt-1 text-[11.5px] text-ink">{t("evidence.shadow.same")}</p>
          <div className="mt-1 flex gap-2">
            <button type="button" data-testid="shadow-agree" disabled={busy} onClick={() => run(async () => { await trustApi.shadowCompare(id, cur.id, true); setCur(null); })} className={`${btn} bg-accent text-white`}>{t("evidence.shadow.yes")}</button>
            <button type="button" data-testid="shadow-differ" disabled={busy} onClick={() => run(async () => { await trustApi.shadowCompare(id, cur.id, false); setCur(null); })} className={`${btn} border border-line text-ink2`}>{t("evidence.shadow.no")}</button>
          </div>
        </div>
      )}
      {err && <p role="alert" className="mt-1 text-[11px] text-[#b4443c]">{err}</p>}
    </div>
  );
}
