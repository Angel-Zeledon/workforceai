"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { annualBudgetApi } from "@/lib/annualBudgetApi";
import { officesApi } from "@/lib/officesApi";
import { money } from "@/lib/contractLogic";
import {
  budgetErrorKey, evenSplit, fiscalMonths, invoiceTone, invoiceTotals, moneyText, parseMoney, planProblems, reopenProblem, spentPct, sum,
  type AbDeptRow, type AbLine, type AbView, type Invoice,
} from "@/lib/annualBudgetLogic";
import { treeOrder, type TreeOffice } from "@/lib/rolloutLogic";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

const inputCls = "min-h-9 w-full rounded-[10px] border border-line bg-panel px-2 text-right font-mono text-[13px] text-ink";

/** What is typed per department: the annual amount and, when the split is by hand, the 12 months (null = even split). */
interface Draft { annual: string; months: string[] | null }

const draftOf = (l: AbLine): Draft => {
  const even = evenSplit(l.annual_cents);
  const same = l.months_cents.length === 12 && l.months_cents.every((m, i) => m === even[i]);
  return { annual: moneyText(l.annual_cents), months: same ? null : l.months_cents.map(moneyText) };
};

/** Lines in cents from what is typed; a department with an invalid number makes the whole thing invalid (null). */
function linesOf(draft: Record<string, Draft>): AbLine[] | null {
  const out: AbLine[] = [];
  for (const [dept_id, d] of Object.entries(draft)) {
    if (d.annual.trim() === "") continue;
    const annual = parseMoney(d.annual);
    if (annual === null) return null;
    let months = evenSplit(annual);
    if (d.months) { const ms = d.months.map(parseMoney); if (ms.some((m) => m === null)) return null; months = ms as number[]; }
    out.push({ dept_id, annual_cents: annual, months_cents: months });
  }
  return out;
}

/**
 * Presupuesto anual (Finanzas): the budget of each department split in 12 months, the sums that must hold down the tree
 * (months ≤ year, children ≤ parent, departments ≤ total), approve / re-open with a reason, and the invoices (read only:
 * the platform's operator issues them). The server is authoritative; the screen warns early.
 */
export function AnnualBudgetPanel() {
  const { t, locale } = useT();
  const thisYear = new Date().getFullYear();
  const [year, setYear] = useState(thisYear);
  const [view, setView] = useState<AbView | null>(null);
  const [invoices, setInvoices] = useState<Invoice[] | null>(null);
  const [offices, setOffices] = useState<TreeOffice[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [total, setTotal] = useState("");
  const [start, setStart] = useState(1);
  const [draft, setDraft] = useState<Record<string, Draft>>({});
  const [openRow, setOpenRow] = useState("");
  const [reopening, setReopening] = useState(false);
  const [reason, setReason] = useState("");
  const [reasonShown, setReasonShown] = useState(false);
  const seq = useRef(0);

  const load = useCallback(async () => {
    const n = ++seq.current;
    try {
      const [v, inv, o] = await Promise.all([annualBudgetApi.get(year), annualBudgetApi.invoices().catch(() => null), officesApi.list().catch(() => null)]);
      if (n !== seq.current) return;
      setView(v); setInvoices(inv); if (o) setOffices(o.offices.map((x) => ({ id: x.id, name: x.name, parent_id: x.parent_id, general: false })));
      const p = v.plan;
      setTotal(p ? moneyText(p.total_cents) : ""); setStart(p?.start_month || 1);
      setDraft(Object.fromEntries((p?.lines ?? []).map((l) => [l.dept_id, draftOf(l)])));
      setErr(null);
    } catch (e) { if (n === seq.current) setErr(e); }
  }, [year]);
  useEffect(() => { void load(); }, [load]);

  const plan = view?.plan ?? null;
  const approved = plan?.status === "approved";
  const editable = !!view?.can_edit && !approved;
  const currency = plan?.currency ?? "";
  const fmt = (cents: number) => (currency ? money(cents / 100, currency, locale) : moneyText(cents));
  const tree = useMemo(() => treeOrder(offices), [offices]);
  const nameOf = useCallback((id: string) => offices.find((o) => o.id === id)?.name ?? id, [offices]);
  const lines = useMemo(() => linesOf(draft), [draft]);
  const totalCents = parseMoney(total);
  const problems = useMemo(() => (lines && totalCents !== null ? planProblems(totalCents, lines, offices) : []), [lines, totalCents, offices]);
  const typedOk = lines !== null && totalCents !== null && totalCents > 0 && lines.length > 0;
  const rows = new Map<string, AbDeptRow>((view?.departments ?? []).map((r) => [r.dept_id, r]));
  const planned = lines ? sum(lines.map((l) => l.annual_cents)) : 0;

  const act = async (action: "save" | "approve" | "reopen", fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setMsg(""); setErr(null);
    try { await fn(); setMsg(ok); await load(); }
    catch (e) {
      const k = e instanceof ApiError ? budgetErrorKey(e.status, e.code, action) : undefined;
      if (k) { setMsg(t(k)); await load(); } else setErr(e);
    } finally { setBusy(false); }
  };

  const setAnnual = (id: string, v: string) => setDraft((d) => ({ ...d, [id]: { annual: v, months: d[id]?.months ?? null } }));
  const setMonth = (id: string, i: number, v: string) => setDraft((d) => {
    const cur = d[id] ?? { annual: "", months: null };
    const base = cur.months ?? evenSplit(parseMoney(cur.annual) ?? 0).map(moneyText);
    return { ...d, [id]: { ...cur, months: base.map((m, k) => (k === i ? v : m)) } };
  });
  const evenOut = (id: string) => setDraft((d) => ({ ...d, [id]: { annual: d[id]?.annual ?? "", months: null } }));
  const years = [thisYear - 1, thisYear, thisYear + 1];
  const monthName = (m: number) => new Intl.DateTimeFormat(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-ES", { month: "short" }).format(new Date(2026, m - 1, 1));

  return (
    <div data-testid="annual-budget-panel" className="mx-auto max-w-5xl space-y-4 px-4 py-4 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-ink">{t("ab.title")} <ConceptHelp id="budget" className="ml-1.5" /></h2>
          <p className="mt-1 max-w-3xl text-[12.5px] text-mute">{t("ab.body")}</p>
        </div>
        <label className="text-[12.5px] text-ink2">
          <span className="mr-2">{t("ab.year")}</span>
          <select data-testid="ab-year" value={year} onChange={(e) => { setYear(Number(e.target.value)); setMsg(""); setView(null); }} className="min-h-9 rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink">
            {years.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        </label>
      </div>

      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "ab.err.load" }} />}
      {msg && <p role="status" data-testid="ab-msg" className="rounded-[10px] border border-line bg-panel px-3 py-2 text-[12.5px] text-ink2">{msg}</p>}
      {!view && err == null && <Loading rows={4} />}

      {view && (
        <section className="rounded-xl border border-line bg-panel p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-[13.5px] font-semibold text-ink">
              {t("ab.plan.title", { year })}
              {plan && <span data-testid="ab-status" className={`ml-2 text-[12px] font-medium ${approved ? "text-ok" : "text-warn"}`}>{t(approved ? "ab.status.approved" : "ab.status.draft")}</span>}
            </h3>
            {plan && approved && <p className="text-[12px] text-mute">{t("ab.approvedBy", { who: plan.approved_by ?? "" })}</p>}
            {plan && !approved && <p className="text-[12px] text-mute">{t("ab.draftBy", { who: plan.updated_by })}</p>}
          </div>
          {!plan && !view.can_edit && <p className="mt-2 text-[12.5px] text-mute" data-testid="ab-none">{t("ab.none.read")}</p>}
          {!plan && view.can_edit && <p className="mt-2 text-[12.5px] text-mute" data-testid="ab-none">{t("ab.none")}</p>}

          {(plan || view.can_edit) && (
            <>
              <div className="mt-3 grid gap-3 sm:grid-cols-3">
                <label className="block text-[11.5px] font-medium text-mute">
                  <span className="mb-1 block">{t("ab.total")}{currency ? ` (${currency})` : ""}</span>
                  <input data-testid="ab-total" inputMode="decimal" value={total} disabled={!editable} onChange={(e) => setTotal(e.target.value)} className={inputCls} />
                </label>
                <label className="block text-[11.5px] font-medium text-mute">
                  <span className="mb-1 block">{t("ab.start")}</span>
                  <select data-testid="ab-start" value={start} disabled={!editable} onChange={(e) => setStart(Number(e.target.value))} className="min-h-9 w-full rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink">
                    {Array.from({ length: 12 }, (_, i) => i + 1).map((m) => <option key={m} value={m}>{monthName(m)}</option>)}
                  </select>
                </label>
                <div className="text-[12.5px] text-ink2">
                  <div className="text-[11.5px] font-medium text-mute">{t("ab.planned")}</div>
                  <div data-testid="ab-planned" className="mt-1 font-mono text-[15px] text-ink">{fmt(planned)}</div>
                  {totalCents !== null && totalCents > 0 && <div className="text-[11.5px] text-mute">{t("ab.planned.of", { pct: Math.round((planned / totalCents) * 100) })}</div>}
                </div>
              </div>

              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-[12.5px]" data-testid="ab-table">
                  <thead className="text-mute">
                    <tr><th className="py-1 font-medium">{t("ab.col.dept")}</th><th className="w-40 text-right font-medium">{t("ab.col.annual")}</th>
                      {approved && <th className="w-48 font-medium">{t("ab.col.spent")}</th>}<th className="w-24" /></tr>
                  </thead>
                  <tbody>
                    {tree.map((o) => {
                      const d = draft[o.id]; const row = rows.get(o.id); const open = openRow === o.id;
                      const bad = problems.filter((p) => p.dept === o.id);
                      return (
                        <Fragment key={o.id}>
                          <tr className="border-t border-line" data-testid={`ab-row-${o.id}`}>
                            <td className="py-1.5" style={{ paddingLeft: o.level * 16 }}>{o.level > 0 && <span aria-hidden className="mr-1 text-mute">›</span>}<span className="text-ink">{o.name}</span></td>
                            <td className="py-1"><input aria-label={t("ab.col.annual")} data-testid={`ab-annual-${o.id}`} inputMode="decimal" value={d?.annual ?? ""} disabled={!editable} placeholder="0" onChange={(e) => setAnnual(o.id, e.target.value)} className={inputCls} /></td>
                            {approved && <td className="px-2">{row ? <Spent row={row} fmt={fmt} /> : <span className="text-mute">—</span>}</td>}
                            <td className="text-right"><button type="button" className="min-h-9 px-2 text-[12px] font-medium text-accent disabled:text-mute" disabled={!d || d.annual.trim() === ""} aria-expanded={open} onClick={() => setOpenRow(open ? "" : o.id)} data-testid={`ab-months-${o.id}`}>{t("ab.months")}</button></td>
                          </tr>
                          {bad.length > 0 && <tr><td colSpan={4} className="pb-1 text-[12px] text-err" style={{ paddingLeft: o.level * 16 }}>{bad.map((p) => t(p.key)).join(" ")}</td></tr>}
                          {open && d && (
                            <tr><td colSpan={4} className="pb-3">
                              <div className="rounded-[10px] bg-panel2/50 p-3" data-testid={`ab-monthgrid-${o.id}`}>
                                <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
                                  {fiscalMonths(start).map((m, i) => {
                                    const typed = d.months ? d.months[i] : moneyText(evenSplit(parseMoney(d.annual) ?? 0)[i]);
                                    const m1 = row?.months[i];
                                    return (
                                      <label key={i} className="block text-[11px] text-mute">
                                        <span className="mb-0.5 block">{monthName(m)}</span>
                                        <input aria-label={`${o.name} ${monthName(m)}`} inputMode="decimal" value={typed} disabled={!editable} onChange={(e) => setMonth(o.id, i, e.target.value)} className={inputCls} />
                                        {approved && m1 && m1.spent_cents != null && <span className="mt-0.5 block text-right font-mono">{t("ab.spent.month", { n: fmt(m1.spent_cents) })}</span>}
                                      </label>
                                    );
                                  })}
                                </div>
                                {(() => { const ms = d.months?.map(parseMoney); const s = ms && ms.every((x) => x !== null) ? sum(ms as number[]) : null; const a = parseMoney(d.annual);
                                  return s !== null && a !== null ? <p className={`mt-2 text-[12px] ${s > a ? "text-err" : "text-mute"}`}>{t("ab.months.sum", { sum: fmt(s), annual: fmt(a) })}</p> : null; })()}
                                {editable && d.months && <button type="button" className="mt-1 min-h-9 text-[12px] font-medium text-accent" onClick={() => evenOut(o.id)}>{t("ab.months.even")}</button>}
                              </div>
                            </td></tr>
                          )}
                        </Fragment>
                      );
                    })}
                    {tree.length === 0 && <tr><td colSpan={4} className="py-2 text-mute">{t("ab.noDepts")}</td></tr>}
                  </tbody>
                </table>
              </div>

              {lines === null && <p role="alert" data-testid="ab-badnumber" className="mt-2 text-[12.5px] text-err">{t("ab.err.number")}</p>}
              {problems.filter((p) => !p.dept).map((p) => <p key={p.key} role="alert" data-testid="ab-problem" className="mt-2 text-[12.5px] text-err">{t(p.key)}</p>)}
              {problems.some((p) => p.dept) && <p role="alert" className="mt-2 text-[12.5px] text-err">{t("ab.err.some", { names: [...new Set(problems.filter((p) => p.dept).map((p) => nameOf(p.dept!)))].join(", ") })}</p>}

              <div className="mt-4 flex flex-wrap items-center gap-2">
                {editable && <Btn kind="primary" data-testid="ab-save" disabled={busy || !typedOk || problems.length > 0}
                  onClick={() => void act("save", () => annualBudgetApi.save(year, { start_month: start, total_cents: totalCents ?? 0, lines: lines ?? [] }), t("ab.saved"))}>{t("ab.save")}</Btn>}
                {plan && !approved && view.can_edit && <Btn kind="ok" data-testid="ab-approve" disabled={busy || problems.length > 0}
                  onClick={() => { if (window.confirm(t("ab.approve.confirm", { year }))) void act("approve", () => annualBudgetApi.approve(year), t("ab.approved")); }}>{t("ab.approve")}</Btn>}
                {plan && !approved && view.can_edit && <span className="text-[11.5px] text-mute">{t("ab.approve.note")}</span>}
                {plan && approved && !reopening && <Btn data-testid="ab-reopen" onClick={() => { setReopening(true); setReason(""); setReasonShown(false); }}>{t("ab.reopen")}</Btn>}
              </div>

              {plan && approved && reopening && (
                <div className="mt-3 space-y-2 rounded-[10px] border border-line p-3" data-testid="ab-reopen-box">
                  <label className="block text-[11.5px] font-medium text-mute">
                    <span className="mb-1 block">{t("ab.reopen.reason")}</span>
                    <textarea data-testid="ab-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} className="w-full rounded-[10px] border border-line bg-panel p-2 text-[13px] text-ink" />
                  </label>
                  {reasonShown && reopenProblem(reason) && <p role="alert" className="text-[12.5px] text-err">{t(reopenProblem(reason))}</p>}
                  <div className="flex gap-2">
                    <Btn kind="primary" disabled={busy} data-testid="ab-reopen-confirm" onClick={() => {
                      if (reopenProblem(reason)) { setReasonShown(true); return; }
                      void act("reopen", async () => { await annualBudgetApi.reopen(year, reason.trim()); setReopening(false); }, t("ab.reopened"));
                    }}>{t("ab.reopen.confirm")}</Btn>
                    <Btn onClick={() => setReopening(false)}>{t("ro.cancel")}</Btn>
                  </div>
                </div>
              )}
            </>
          )}
        </section>
      )}

      {invoices && <InvoiceList list={invoices} locale={locale} />}
    </div>
  );
}

function Spent({ row, fmt }: { row: AbDeptRow; fmt: (c: number) => string }) {
  const { t } = useT();
  const pct = spentPct(row.spent_cents, row.annual_cents);
  return (
    <div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-line" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={t("ab.col.spent")}><div className={`h-full ${row.spent_cents > row.annual_cents ? "bg-err" : "bg-accent"}`} style={{ width: `${pct}%` }} /></div>
      <div className="mt-0.5 font-mono text-[11.5px] text-ink2">{fmt(row.spent_cents)}</div>
    </div>
  );
}

function InvoiceList({ list, locale }: { list: Invoice[]; locale: "es" | "en" | "pt" }) {
  const { t } = useT();
  const tot = invoiceTotals(list);
  const cur = list[0]?.currency ?? "";
  const day = (iso: string) => new Date(iso).toLocaleDateString(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-CR");
  const tone = { ok: "text-ok", warn: "text-warn", err: "text-err", mute: "text-mute" };
  return (
    <section data-testid="invoice-list" className="rounded-xl border border-line bg-panel p-4">
      <h3 className="text-[13.5px] font-semibold text-ink">{t("inv.title")}</h3>
      <p className="mt-1 text-[12.5px] text-mute">{t("inv.body")}</p>
      {list.length === 0 ? <p className="mt-2 text-[12.5px] text-mute" data-testid="inv-empty">{t("inv.none")}</p> : (
        <>
          <p className="mt-2 text-[12.5px] text-ink2" data-testid="inv-summary">{t("inv.summary", { open: money(tot.open_cents / 100, cur, locale), overdue: tot.overdue })}</p>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-left text-[12.5px]">
              <thead className="text-mute"><tr>
                <th className="py-1 font-medium">{t("inv.col.number")}</th><th className="font-medium">{t("inv.col.issued")}</th><th className="font-medium">{t("inv.col.due")}</th>
                <th className="text-right font-medium">{t("inv.col.total")}</th><th className="pl-3 font-medium">{t("inv.col.status")}</th>
              </tr></thead>
              <tbody>
                {list.map((i) => (
                  <tr key={i.id} className="border-t border-line" data-testid={`inv-${i.id}`}>
                    <td className="py-1.5 font-mono">{i.number}{i.po_number ? <span className="ml-2 text-mute">{t("inv.po", { po: i.po_number })}</span> : null}</td>
                    <td>{day(i.issue_date)}</td><td>{day(i.due_date)}</td>
                    <td className="text-right font-mono">{money(i.total_cents / 100, i.currency, locale)}</td>
                    <td className={`pl-3 font-medium ${tone[invoiceTone(i)]}`}>{i.status === "issued" && i.overdue ? t("inv.status.overdue", { n: i.days_overdue ?? 0 }) : t(`inv.status.${i.status}`)}{i.status === "void" && i.void_reason ? <span className="block text-[11px] font-normal text-mute">{i.void_reason}</span> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
