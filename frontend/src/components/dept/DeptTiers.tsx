"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { ruleErrorKey } from "@/lib/overridesLogic";
import { deptTiersApi, TIER_APPROVERS, type TierRow, type TiersView } from "@/lib/deptTiersApi";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

/** «Aprobaciones por monto» of a department, in «Mi departamento» › Reglas: who approves each level and from what amount,
 *  on top of the company's matrix (it can only add supervision; the strictest approver wins). The direction sets anything,
 *  the leader only makes it stricter (the server refuses the rest). */
export function DeptTiers({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [view, setView] = useState<TiersView | null>(null);
  const [hidden, setHidden] = useState(false);
  const [rows, setRows] = useState<TierRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const load = async () => {
    try { const v = await deptTiersApi.get(officeId); setView(v); setRows(v.rows); }
    catch { setHidden(true); }
  };
  useEffect(() => { void load(); }, [officeId]); // eslint-disable-line react-hooks/exhaustive-deps

  if (hidden || !view) return null;
  const locked = view.other > 0; // rows this screen cannot show as a level: they are kept as they are
  const set = (i: number, p: Partial<TierRow>) => { setRows(rows.map((r, j) => (j === i ? { ...r, ...p } : r))); setMsg(""); };
  const save = async () => {
    setBusy(true); setError(""); setMsg("");
    try { await deptTiersApi.put(officeId, rows, view.currency); setMsg(t("depttiers.saved")); await load(); }
    catch (e) { const k = ruleErrorKey((e as { code?: string } | null)?.code); setError(k ? t(k) : errorText(e)); }
    setBusy(false);
  };

  return (
    <section className="rounded-xl border border-line bg-panel p-3 sm:p-4" data-testid="dept-tiers" aria-label={t("depttiers.title")}>
      <h3 className="text-[14px] font-semibold">{t("depttiers.title")} <ConceptHelp id="approvalLevel" className="ml-1.5" /></h3>
      <p className="mt-0.5 text-[12px] text-mute">{t(view.lower_only ? "depttiers.help.leader" : "depttiers.help")}</p>
      {view.inherited > 0 && <p className="mt-1 text-[12px] text-mute">{t("depttiers.inherited", { n: view.inherited })}</p>}
      {locked && <p role="status" className="mt-2 text-[12px] text-mute">{t("depttiers.locked")}</p>}

      {!locked && (
        <ul className="mt-3 flex flex-col gap-2">
          {rows.length === 0 && <li className="text-[12px] text-mute">{t("depttiers.none")}</li>}
          {rows.map((r, i) => (
            <li key={i} className="flex flex-wrap items-end gap-2" data-testid="dept-tier-row">
              <span className="pb-2 text-[12px] font-semibold text-mute">{t("depttiers.level", { n: i + 1 })}</span>
              <label className="flex flex-col gap-1 text-[12px] font-semibold">{t("depttiers.approver")}
                <select value={r.approver} onChange={(e) => set(i, { approver: e.target.value })} className={inputCls}>
                  {TIER_APPROVERS.map((a) => <option key={a} value={a}>{t(`depttiers.approver.${a}`)}</option>)}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-[12px] font-semibold">{t("depttiers.from", { cur: view.currency })}
                <input inputMode="decimal" disabled={i === 0} value={i === 0 ? "0" : String(r.from)} onChange={(e) => set(i, { from: Number(e.target.value.replace(/[^0-9.]/g, "")) || 0 })} className={inputCls} />
              </label>
              <button type="button" onClick={() => { setRows(rows.filter((_, j) => j !== i)); setMsg(""); }} className={btnGhost}>{t("depttiers.remove")}</button>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" data-testid="dept-tiers-error" className="mt-2 text-[12px] font-semibold text-red-600">{error}</p>}
      {!locked && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button type="button" onClick={() => setRows([...rows, { approver: "dept_lead", from: rows.length ? (rows[rows.length - 1].from || 0) + 1000 : 0 }])} className={btnGhost}>{t("depttiers.add")}</button>
          <button type="button" data-testid="dept-tiers-save" disabled={busy} onClick={() => void save()} className={btnPrimary}>{t("depttiers.save")}</button>
          {msg && <p role="status" className="text-[12px] text-mute">{msg}</p>}
        </div>
      )}
    </section>
  );
}
