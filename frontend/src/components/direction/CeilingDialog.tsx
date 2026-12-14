"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { branchApi } from "@/lib/branchApi";
import { ceilingChoices, loweredLine, type CeilingResult, type CeilingView } from "@/lib/branchLogic";
import type { DirectionRow } from "@/lib/directionLogic";
import { Btn, Loading } from "../ui";
import { BranchModal } from "./BranchModal";

/**
 * The most autonomy any agent of a department and of everything under it can have. The strictest ceiling along the path
 * wins. A leader can only lower it; the direction can also raise or remove it. Before saving, a dry run says how many agents
 * would be put at a more careful level.
 */
export function CeilingDialog({ row, onClose, onDone }: { row: DirectionRow; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const [view, setView] = useState<CeilingView | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [dry, setDry] = useState<CeilingResult | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { branchApi.ceiling(row.id).then((v) => { setView(v); setPick(v.own); }).catch(setErr); }, [row.id]);
  useEffect(() => {
    setDry(null);
    if (!view || pick === null || pick === view.own) return;
    let live = true;
    branchApi.setCeiling(row.id, pick, true).then((r) => { if (live) { setDry(r); setErr(null); } }).catch((e) => { if (live) setErr(e); });
    return () => { live = false; };
  }, [pick]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    if (pick === null) return;
    setBusy(true);
    try { await branchApi.setCeiling(row.id, pick, false); onDone(); } catch (e) { setErr(e); } finally { setBusy(false); }
  };

  const choices = view ? ceilingChoices(view) : [];
  const label = (l: string) => (l ? t(`autonomy.${l}`) : t("branch.ce.noneOwn"));
  return (
    <BranchModal title={t("branch.ce.title", { name: row.name })} testid="branch-ceiling-dialog" err={err} onClose={onClose}
      actions={<Btn data-testid="branch-ceiling-save" kind="primary" disabled={busy || !view || pick === null || pick === view.own || !!err} onClick={() => void save()}>{t("branch.ce.save")}</Btn>}>
      {!view && err == null && <Loading rows={2} />}
      {view && (
        <>
          <p className="text-[13px] text-ink2">{t("branch.ce.intro")} <ConceptHelp id="autonomyCeiling" className="ml-1.5" /></p>
          <dl className="grid grid-cols-2 gap-2 text-[12.5px]">
            <div><dt className="text-mute">{t("branch.ce.own")}</dt><dd className="font-semibold">{label(view.own)}</dd></div>
            <div><dt className="text-mute">{t("branch.ce.inherited")}</dt><dd className="font-semibold">{view.inherited ? `${label(view.inherited)}${view.by?.name ? ` (${view.by.name})` : ""}` : t("branch.ce.noneOwn")}</dd></div>
          </dl>
          {!view.can_set && <p className="text-[13px] text-ink2">{t("branch.ce.readonly")}</p>}
          {view.can_set && (
            <div role="radiogroup" aria-label={t("branch.ce.title", { name: row.name })} className="space-y-1.5">
              {choices.map((l) => (
                <label key={l || "none"} className="flex min-h-10 cursor-pointer items-center gap-2 rounded-[10px] border border-line px-3 py-1.5 has-[:checked]:border-accent has-[:checked]:bg-accent-soft">
                  <input type="radio" name="ceiling" data-testid={`branch-ceiling-${l || "none"}`} checked={pick === l} onChange={() => setPick(l)} />
                  <span>{label(l)}</span>
                </label>
              ))}
              {!view.can_loosen && <p className="text-[12.5px] text-mute">{t("branch.ce.onlyDown")}</p>}
            </div>
          )}
          {dry && <p role="status" data-testid="branch-ceiling-dry" className="rounded-[10px] bg-panel2 px-3 py-2 text-[13px]">{(() => { const l = loweredLine(dry.lowered.length); return t(l.key, l.vars); })()}</p>}
        </>
      )}
    </BranchModal>
  );
}
