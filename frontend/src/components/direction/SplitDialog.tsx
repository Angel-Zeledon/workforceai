"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { fmtUsd } from "@/lib/i18n-core";
import { branchApi } from "@/lib/branchApi";
import { sharesToSend, sharesTotal, shareAmount, splitProblem, unassignedUsd, type SplitView } from "@/lib/branchLogic";
import type { DirectionRow } from "@/lib/directionLogic";
import { Btn, Loading } from "../ui";
import { BranchModal } from "./BranchModal";

/**
 * Splits the monthly limit of a department among the departments that hang directly from it, by percentage (the sum cannot
 * pass 100). Next to each percentage the screen says what that child gets; a child cannot get more than the parent allows.
 * Going over a limit later follows the usual behaviour of the limit (warn, ask for approval or stop).
 */
export function SplitDialog({ row, onClose, onDone }: { row: DirectionRow; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const [view, setView] = useState<SplitView | null>(null);
  const [pcts, setPcts] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    branchApi.split(row.id).then((v) => { setView(v); setPcts(Object.fromEntries(v.children.map((c) => [c.office.id, c.pct ? String(c.pct) : ""]))); }).catch(setErr);
  }, [row.id]);

  const list = useMemo(() => sharesToSend(pcts), [pcts]);
  const problem = splitProblem(pcts);
  const total = sharesTotal(list);

  const save = async () => {
    setBusy(true);
    try { await branchApi.setSplit(row.id, list); onDone(); } catch (e) { setErr(e); } finally { setBusy(false); }
  };

  return (
    <BranchModal title={t("branch.sp.title", { name: row.name })} testid="branch-split-dialog" err={err} onClose={onClose}
      actions={<Btn data-testid="branch-split-save" kind="primary" disabled={busy || !view || !view.can_split || !!problem} onClick={() => void save()}>{t("branch.sp.save")}</Btn>}>
      {!view && err == null && <Loading rows={3} />}
      {view && (
        <>
          <p className="text-[13px] text-ink2">{t("branch.sp.intro")}</p>
          {view.limit_usd <= 0
            ? <p role="alert" className="rounded-[10px] border border-err/25 bg-err/5 px-3 py-2 text-[13px] text-ink2">{t("branch.err.no_limit_to_split")}</p>
            : view.children.length === 0
              ? <p className="text-[13px] text-ink2">{t("branch.sp.nochildren")}</p>
              : (
                <>
                  <p className="text-[13px]">{t("branch.sp.limit", { usd: fmtUsd(view.limit_usd) })}</p>
                  <ul className="space-y-2">
                    {view.children.map((c) => {
                      const raw = pcts[c.office.id] ?? "";
                      const n = Number(raw.replace(",", ".")) || 0;
                      return (
                        <li key={c.office.id} className="flex flex-wrap items-center gap-2">
                          <label htmlFor={`sp-${c.office.id}`} className="min-w-0 flex-1 truncate text-[13.5px] font-medium">{c.office.name}</label>
                          <input id={`sp-${c.office.id}`} data-testid={`branch-split-pct-${c.office.id}`} inputMode="decimal" value={raw} placeholder="0"
                            onChange={(e) => setPcts((p) => ({ ...p, [c.office.id]: e.target.value }))}
                            className="min-h-10 w-20 rounded-[10px] border border-line-strong bg-panel px-2 text-right text-[13.5px]" />
                          <span className="text-[13px] text-mute">%</span>
                          <span data-testid={`branch-split-gets-${c.office.id}`} className="w-24 text-right text-[13px] font-semibold">{n > 0 ? fmtUsd(shareAmount(view.limit_usd, n)) : "—"}</span>
                        </li>
                      );
                    })}
                  </ul>
                  <p data-testid="branch-split-total" className={`text-[13px] ${problem ? "font-medium text-err" : "text-ink2"}`}>
                    {t("branch.sp.total", { pct: total, left: fmtUsd(unassignedUsd(view.limit_usd, list)) })}
                  </p>
                  {problem && <p role="alert" className="text-[13px] text-err">{t(problem)}</p>}
                </>
              )}
        </>
      )}
    </BranchModal>
  );
}
