"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { bizworkApi, budgetTemplate, type BudgetLine, type BudgetSheet } from "@/lib/bizworkApi";
import { lineTotal, money, parseAmount, sheetIssues } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad } from "./shared";

const blank = (): BudgetLine => ({ category: "", concept: "", months: Array(12).fill(null) });

/** «Presupuesto del año»: each department fills the same template (a concept, twelve months); the sums are checked before
 *  it goes to the direction, who see all the departments added up and who has not sent theirs. */
export function BudgetPanel({ officeId, officeName, branch, consolidate }: { officeId: string; officeName: string; branch: { id: string; name: string }[]; consolidate: boolean }) {
  const { t } = useT();
  const [year, setYear] = useState(new Date().getUTCFullYear() + 1);
  const sheet = useLoad(() => bizworkApi.sheet(officeId, year), [officeId, year]);
  const act = useAction();
  const [lines, setLines] = useState<BudgetLine[]>([blank()]);
  const [saved, setSaved] = useState(false);
  const [raw, setRaw] = useState<string[][]>([]); // what is typed in each month cell
  useEffect(() => {
    const l = sheet.data?.sheet.lines?.length ? sheet.data.sheet.lines : [blank()];
    setLines(l); setRaw(l.map((x) => x.months.map((m) => (m == null ? "" : String(m))))); setSaved(false);
  }, [sheet.data]);

  const submitted = !!sheet.data?.sheet.submitted;
  const local = sheetIssues(lines);
  const setCell = (i: number, m: number, v: string) => {
    const r = raw.map((x) => [...x]); r[i][m] = v; setRaw(r);
    const next = lines.map((l) => ({ ...l, months: [...l.months] })); next[i].months[m] = parseAmount(v); setLines(next);
  };
  const setField = (i: number, k: "category" | "concept", v: string) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)));
  const addLine = () => { setLines([...lines, blank()]); setRaw([...raw, Array(12).fill("")]); };
  const filled = lines.filter((l) => l.concept.trim());
  const save = () => act.run(async () => { const r = await bizworkApi.saveBudget(officeId, year, { lines: filled }); sheet.setData(r); setSaved(true); });
  const submit = () => act.run(async () => { await bizworkApi.saveBudget(officeId, year, { lines: filled }); await bizworkApi.submitBudget(officeId, year); sheet.reload(); });
  const download = () => act.run(async () => {
    const { blob, name } = await budgetTemplate(officeName, year);
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click(); URL.revokeObjectURL(a.href);
  });
  const total = filled.reduce((s, l) => s + lineTotal(l.months), 0);

  return (
    <div className="grid gap-6" data-testid="bz-budget">
      <section>
        <PanelHead title={t("bz.bu.title", { name: officeName })} hint={t("bz.bu.hint")} actions={
          <>
            <Field label={t("bz.bu.year")}><input type="number" value={year} min={2000} max={2100} onChange={(e) => setYear(Number(e.target.value) || year)} className={`${inputCls} w-24`} /></Field>
            <button type="button" className={btnGhost} onClick={download} disabled={act.busy}>{t("bz.bu.template")}</button>
          </>
        } />
        <ErrorNote err={sheet.err} onRetry={sheet.reload} />
        {!sheet.data && !sheet.err && <Loading rows={3} />}
        {sheet.data && (
          <div className="grid gap-3">
            {submitted && <p className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-2 text-[12.5px] text-emerald-800">{t("bz.bu.submitted")}</p>}
            <div className="overflow-x-auto rounded-[10px] border border-line">
              <table className="w-full min-w-[980px] border-collapse text-[12px]">
                <thead><tr className="bg-panel2 text-left text-mute"><th className="px-2 py-1.5">{t("bz.bu.category")}</th><th className="px-2 py-1.5">{t("bz.bu.concept")}</th>{Array.from({ length: 12 }, (_, m) => <th key={m} className="px-1 py-1.5 text-right">{m + 1}</th>)}<th className="px-2 py-1.5 text-right">{t("bz.bu.total")}</th></tr></thead>
                <tbody>
                  {lines.map((l, i) => (
                    <tr key={i} className="border-t border-line" data-testid="bz-bu-line">
                      <td className="px-1 py-1"><input disabled={submitted} value={l.category} onChange={(e) => setField(i, "category", e.target.value)} className={`${inputCls} !py-1`} /></td>
                      <td className="px-1 py-1"><input disabled={submitted} value={l.concept} onChange={(e) => setField(i, "concept", e.target.value)} className={`${inputCls} !py-1`} data-testid="bz-bu-concept" /></td>
                      {Array.from({ length: 12 }, (_, m) => <td key={m} className="px-0.5 py-1"><input disabled={submitted} value={raw[i]?.[m] ?? ""} inputMode="decimal" onChange={(e) => setCell(i, m, e.target.value)} aria-label={t("bz.bu.month", { n: m + 1 })} className={`${inputCls} !px-1 !py-1 text-right`} /></td>)}
                      <td className="px-2 py-1 text-right font-semibold text-ink">{money(lineTotal(l.months))}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot><tr className="border-t border-line bg-panel2"><td colSpan={14} className="px-2 py-1.5 text-right font-semibold text-ink">{t("bz.bu.sheetTotal")}</td><td className="px-2 py-1.5 text-right font-semibold text-ink" data-testid="bz-bu-total">{money(total)}</td></tr></tfoot>
              </table>
            </div>
            {!submitted && (
              <div className="flex flex-wrap items-center gap-2">
                <button type="button" className={btnGhost} onClick={addLine}>{t("bz.bu.addLine")}</button>
                <button type="button" data-testid="bz-bu-save" className={btnGhost} disabled={act.busy || filled.length === 0} onClick={save}>{t("bz.save")}</button>
                <button type="button" data-testid="bz-bu-submit" className={btnPrimary} disabled={act.busy || filled.length === 0 || local.length > 0} onClick={submit}>{t("bz.bu.submit")}</button>
                {saved && <span className="text-[12.5px] text-emerald-700">{t("bz.saved")}</span>}
              </div>
            )}
            {(sheet.data.issues?.length > 0 || local.length > 0) && (
              <ul className="grid gap-1 text-[12.5px] text-amber-800" data-testid="bz-bu-issues">
                {(sheet.data.issues.length ? sheet.data.issues : local).map((x, i) => <li key={i}>{x.line ? t("bz.bu.issue.line", { n: x.line, what: t(`bz.bu.issue.${x.kind}`) }) : t(`bz.bu.issue.${x.kind}`)}</li>)}
              </ul>
            )}
            <ErrorNote err={act.err} />
          </div>
        )}
      </section>
      {consolidate && <Consolidation year={year} branch={branch} />}
    </div>
  );
}

function Consolidation({ year, branch }: { year: number; branch: { id: string; name: string }[] }) {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => bizworkApi.consolidated(year, branch.map((b) => b.id)), [year, branch.map((b) => b.id).join(",")]);
  const name = (id: string) => branch.find((b) => b.id === id)?.name ?? id;
  return (
    <section data-testid="bz-consolidation">
      <PanelHead title={t("bz.co.title", { year })} hint={t("bz.co.hint")} actions={data ? <Pill tone={data.sum_check_ok ? "ok" : "bad"}>{t(data.sum_check_ok ? "bz.co.sumOk" : "bz.co.sumBad")}</Pill> : undefined} />
      <ErrorNote err={err} onRetry={reload} />
      {!data && !err && <Loading rows={2} />}
      {data && (
        <div className="grid gap-3">
          <Card className="flex flex-wrap items-baseline justify-between gap-2"><span className="text-[13px] text-ink2">{t("bz.co.total")}</span><span className="text-[20px] font-semibold text-ink" data-testid="bz-co-total">{money(data.total)}</span>{data.delta_pct != null && <Pill tone="info">{t("bz.co.delta", { pct: Math.round(data.delta_pct) })}</Pill>}</Card>
          {Object.keys(data.by_office).length === 0 && <Empty>{t("bz.co.empty")}</Empty>}
          <ul className="grid gap-1.5">{Object.entries(data.by_office).map(([id, v]) => <li key={id} className="flex justify-between rounded-lg border border-line bg-panel px-3 py-1.5 text-[13px]"><span>{name(id)}</span><span className="font-semibold">{money(v)}</span></li>)}</ul>
          {data.missing.length > 0 && <p className="text-[12.5px] text-amber-800" data-testid="bz-co-missing">{t("bz.co.missing", { names: data.missing.map(name).join(", ") })}</p>}
          {data.draft.length > 0 && <p className="text-[12.5px] text-mute">{t("bz.co.draft", { names: data.draft.map(name).join(", ") })}</p>}
        </div>
      )}
    </section>
  );
}

export type { BudgetSheet };
