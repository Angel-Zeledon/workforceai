"use client";
import { useEffect, useId, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { reorgApi } from "@/lib/reorgApi";
import { EMPTY_MERGE, budgetNote, renamedPositions, toggleLeader, workItems, type MergeForm, type MergePlan } from "@/lib/reorgLogic";
import { ReorgError } from "../agents/AgentMove";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

const usd = (n: number) => `USD ${Math.round(n).toLocaleString()}`;

function Line({ children, testid }: { children: React.ReactNode; testid?: string }) {
  return <li data-testid={testid} className="text-[13px] text-ink2">{children}</li>;
}

/** Merge a department into another, or delete one that still holds something (the same steps: it needs a destination).
 *  The preview comes from the server and says what moves; nothing is written until «Fusionar». */
export function MergeOfficeDialog({ officeId, officeName, mode, onClose, onDone }: {
  officeId: string; officeName: string; mode: "merge" | "delete"; onClose: () => void; onDone: () => void;
}) {
  const { t } = useT();
  const uid = useId();
  const [offices, setOffices] = useState<OfficeView[] | null>(null);
  const [form, setForm] = useState<MergeForm>(EMPTY_MERGE);
  const [plan, setPlan] = useState<MergePlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);

  useEffect(() => { officesApi.list().then((r) => setOffices(r.offices)).catch(setErr); }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [busy, onClose]);
  const options = useMemo(() => (offices ?? []).filter((o) => o.id !== officeId && !o.general && o.can_enter), [offices, officeId]);
  useEffect(() => {
    setPlan(null);
    if (!form.into) return;
    let live = true;
    setErr(null);
    reorgApi.mergePreview(officeId, form).then((p) => live && setPlan(p)).catch((e) => live && setErr(e));
    return () => { live = false; };
  }, [officeId, form]);

  const go = async () => {
    setBusy(true); setErr(null);
    try { await reorgApi.merge(officeId, form); await useStore.getState().loadAll().catch(() => {}); onDone(); }
    catch (e) { setErr(e); setBusy(false); }
  };
  const into = plan?.into.name ?? "";
  const renamed = plan ? renamedPositions(plan) : [];
  const note = plan ? budgetNote(plan.budget) : "same";
  const work = plan ? workItems(plan) : 0;

  return (
    <div className="fixed inset-0 z-[70] flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div role="dialog" aria-modal="true" aria-labelledby={`${uid}-h`} data-testid="merge-dialog" className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-t-[10px] border border-line bg-white p-4 shadow-xl sm:rounded-[10px]">
        <h2 id={`${uid}-h`} className="text-[15px] font-semibold text-ink">{t(mode === "delete" ? "reorg.merge.deleteTitle" : "reorg.merge.title", { name: officeName })}</h2>
        <p className="mt-1 text-[12.5px] text-ink2">{t(mode === "delete" ? "reorg.merge.deleteIntro" : "reorg.merge.intro", { name: officeName })}</p>
        <label className="mt-3 grid gap-1 text-[12px] font-semibold text-ink">
          {t("reorg.merge.into")}
          <select value={form.into} onChange={(e) => setForm({ ...EMPTY_MERGE, into: e.target.value })} className={inputCls} data-testid="merge-into" disabled={!offices}>
            <option value="">{t("reorg.move.pick")}</option>
            {options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </label>
        {offices && options.length === 0 && <p className="mt-2 text-[12px] text-amber-700">{t("reorg.merge.noDest")}</p>}
        {form.into && !plan && err == null && <p className="mt-3 text-[13px] text-mute">{t("reorg.move.loading")}</p>}
        {plan && (
          <ul className="mt-3 grid gap-2 border-t border-line pt-3" data-testid="merge-summary">
            {plan.agents.length > 0 && <Line testid="merge-agents">{t("reorg.merge.agents", { n: plan.agents.length })} {t("reorg.merge.agentsNote")}</Line>}
            {(plan.positions ?? []).length > 0 && <Line testid="merge-positions">{t("reorg.merge.positions", { n: (plan.positions ?? []).length })}
              {renamed.map((r) => <span key={r.from} className="block text-[12px] text-mute">{t("reorg.merge.renamed", { from: r.from, to: r.to })}</span>)}</Line>}
            {plan.members.length > 0 && <Line testid="merge-people">{t("reorg.merge.people", { n: plan.members.length })} {t("reorg.merge.peopleNote")}</Line>}
            {plan.leaders.length > 0 && (
              <li className="grid gap-1 text-[13px] text-ink2" data-testid="merge-leaders">
                <span className="font-semibold">{t("reorg.merge.leaders", { into })}</span>
                {plan.leaders.map((l) => (
                  <label key={l.id} className="flex items-center gap-2">
                    <input type="checkbox" checked={form.keepLeaders.includes(l.id)} onChange={() => setForm((f) => ({ ...f, keepLeaders: toggleLeader(f.keepLeaders, l.id) }))} className="h-4 w-4 accent-[#0A66C2]" />
                    {l.name}
                  </label>
                ))}
              </li>
            )}
            {(plan.files > 0 || plan.folders > 0) && <Line testid="merge-files">{t("reorg.merge.files", { files: plan.files, folders: plan.folders, folder: plan.folder, into })}</Line>}
            {plan.notes > 0 && <Line>{t("reorg.merge.notes", { n: plan.notes, into })}</Line>}
            {work > 0 && <Line>{t("reorg.merge.work", { n: work, into })}</Line>}
            <Line testid="merge-budget">
              <strong>{t("reorg.merge.budget")}. </strong>
              {note === "same" && (plan.budget.from_usd > 0 ? t("reorg.merge.budgetSame") : null)}
              {note === "differs" && t("reorg.merge.budgetDiff", { from: officeName, fromUsd: usd(plan.budget.from_usd), into, intoUsd: usd(plan.budget.into_usd) })}
              {note === "noneInto" && t("reorg.merge.budgetNoneInto", { from: officeName, fromUsd: usd(plan.budget.from_usd), into })}
              {note === "noneFrom" && t("reorg.merge.budgetNone", { name: officeName, into })}
            </Line>
            {plan.house_rules && <Line testid="merge-rules">{t("reorg.merge.rules", { name: officeName, into })}</Line>}
          </ul>
        )}
        <ReorgError err={err} className="mt-3" />
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy} className={btnGhost} data-testid="merge-cancel">{t("reorg.cancel")}</button>
          <button type="button" onClick={() => void go()} disabled={busy || !plan} className={mode === "delete" ? btnDanger : btnPrimary} data-testid="merge-confirm">{t(mode === "delete" ? "reorg.merge.deleteConfirm" : "reorg.merge.confirm")}</button>
        </div>
      </div>
    </div>
  );
}
