"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { deptopsApi, type ClosePeriod, type CloseTask, type FpaReport } from "@/lib/deptopsApi";
import { money, nextTaskStates, taskTone } from "@/lib/deptopsLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad, usePeople } from "../bizwork/shared";
import { DopsError, sel } from "./shared";

const thisPeriod = () => new Date().toISOString().slice(0, 7);

/** «Cierre del mes»: the month-end close as a checklist with a state, an owner and a due business day per task; an
 *  exception needs a note and a date and is accepted by a leader who is not the owner. */
export function ClosePanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const people = usePeople();
  const { data, err, reload } = useLoad(() => deptopsApi.periods(officeId), [officeId]);
  const act = useAction();
  const [period, setPeriod] = useState(thisPeriod());
  const [task, setTask] = useState({ title: "", due: 5, review: false });
  const [open, setOpen] = useState("");
  const who = (id?: string) => people.find((p) => p.id === id)?.name ?? "";
  const periods = data?.periods ?? [];
  const run = (f: () => Promise<unknown>) => act.run(async () => { await f(); reload(); });
  const move = (tk: CloseTask, to: string) => {
    if (to === "exception") {
      const note = window.prompt(t("dops.close.exceptionNote")) ?? "";
      const due = window.prompt(t("dops.close.exceptionDue")) ?? "";
      if (!note.trim() || !due.trim()) return;
      return run(() => deptopsApi.setStatus(tk.id, to, note, due));
    }
    return run(() => deptopsApi.setStatus(tk.id, to));
  };
  return (
    <div className="grid gap-5" data-testid="dops-close">
      <section>
        <PanelHead title={t("dops.close.title")} hint={t("dops.close.hint")} />
        <Card className="flex flex-wrap items-end gap-2.5">
          <Field label={t("dops.close.period")}><input type="month" value={period} onChange={(e) => setPeriod(e.target.value)} className={inputCls} /></Field>
          <button type="button" className={btnPrimary} disabled={act.busy || !period} data-testid="dops-close-open" onClick={() => run(() => deptopsApi.openPeriod(officeId, period))}>{t("dops.close.open")}</button>
        </Card>
        <DopsError err={act.err} />
      </section>
      <DopsError err={err} onRetry={reload} />
      {!data && !err && <Loading rows={3} />}
      {data && periods.length === 0 && <Empty>{t("dops.close.empty")}</Empty>}
      {periods.map((p: ClosePeriod) => (
        <Card key={p.id} testid="dops-close-period" className="grid gap-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-[14px] font-semibold text-ink">{p.period}</h3>
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill tone={p.status === "closed" ? "ok" : "info"}>{t(`dops.close.p.${p.status}`)}</Pill>
              <Pill tone="mute">{t("dops.close.progress", { done: p.done, total: p.tasks.length })}</Pill>
              {p.overdue > 0 && <Pill tone="bad">{t("dops.close.overdue", { n: p.overdue })}</Pill>}
              {p.exceptions > 0 && <Pill tone="warn">{t("dops.close.exceptions", { n: p.exceptions })}</Pill>}
              <button type="button" className={btnGhost} onClick={() => setOpen(open === p.id ? "" : p.id)}>{open === p.id ? t("dops.hide") : t("dops.show")}</button>
              {p.status !== "closed" && <button type="button" className={btnPrimary} disabled={!p.ready_to_close || act.busy} onClick={() => run(() => deptopsApi.closePeriod(p.id))}>{t("dops.close.finish")}</button>}
            </div>
          </div>
          {open === p.id && (
            <>
              <ul className="grid gap-1.5">
                {p.tasks.map((tk) => (
                  <li key={tk.id} data-testid="dops-close-task" className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-line px-3 py-2 text-[13px]">
                    <div className="min-w-0">
                      <p className="font-medium text-ink">{tk.code ? t(`dops.close.t.${tk.code}`) : tk.title}</p>
                      <p className="text-[12px] text-mute">{t("dops.close.due", { day: tk.due_bd, date: tk.due ?? "" })}{tk.owner_id ? ` · ${who(tk.owner_id) || t("dops.close.owner")}` : ` · ${t("dops.close.noOwner")}`}</p>
                      {tk.status === "exception" && <p className="text-[12px] text-amber-800">{tk.exception_note} · {tk.exception_due}{tk.accepted_by ? ` · ${t("dops.close.accepted")}` : ""}</p>}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Pill tone={taskTone(tk.status, tk.overdue)}>{tk.overdue && tk.status !== "done" ? t("dops.close.late") : t(`dops.close.s.${tk.status}`)}</Pill>
                      {p.status !== "closed" && nextTaskStates(tk.status, tk.need_review).map((s) => (
                        <button key={s} type="button" className={btnGhost} disabled={act.busy} onClick={() => move(tk, s)}>{t(`dops.close.to.${s}`)}</button>
                      ))}
                      {tk.status === "in_review" && p.status !== "closed" && <button type="button" className={btnPrimary} disabled={act.busy} onClick={() => run(() => deptopsApi.review(tk.id, true))}>{t("dops.close.approve")}</button>}
                      {tk.status === "exception" && !tk.accepted_by && <button type="button" className={btnGhost} disabled={act.busy} onClick={() => run(() => deptopsApi.acceptException(tk.id))}>{t("dops.close.accept")}</button>}
                    </div>
                  </li>
                ))}
              </ul>
              {p.status !== "closed" && (
                <div className="flex flex-wrap items-end gap-2">
                  <Field label={t("dops.close.newTask")}><input value={task.title} onChange={(e) => setTask({ ...task, title: e.target.value })} className={inputCls} /></Field>
                  <Field label={t("dops.close.dueBd")}><input type="number" min={1} max={30} value={task.due} onChange={(e) => setTask({ ...task, due: Number(e.target.value) })} className={`${inputCls} w-20`} /></Field>
                  <label className="flex min-h-9 items-center gap-1.5 text-[12.5px] text-ink2"><input type="checkbox" checked={task.review} onChange={(e) => setTask({ ...task, review: e.target.checked })} />{t("dops.close.needReview")}</label>
                  <button type="button" className={btnGhost} disabled={!task.title.trim() || act.busy} onClick={() => run(async () => { await deptopsApi.addTask(p.id, task.title, task.due, task.review); setTask({ title: "", due: 5, review: false }); })}>{t("dops.close.addTask")}</button>
                </div>
              )}
            </>
          )}
        </Card>
      ))}
    </div>
  );
}

/** «Presupuesto contra real»: the budget of the department and its branch against what was spent, year to date, with the
 *  explanation of each material variance and where it comes from. */
export function FpaPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);
  const { data, err, reload } = useLoad<FpaReport>(() => deptopsApi.fpa(officeId, year, month), [officeId, year, month]);
  const act = useAction();
  const [ex, setEx] = useState<{ office: string; category: string; text: string; source: string } | null>(null);
  const [act2, setAct] = useState({ category: "", amount: "", source: "" });
  const cur = data?.currency ?? "";
  return (
    <div className="grid gap-5" data-testid="dops-fpa">
      <section>
        <PanelHead title={t("dops.fpa.title")} hint={t("dops.fpa.hint")} actions={
          <>
            <select aria-label={t("dops.fpa.month")} value={month} onChange={(e) => setMonth(Number(e.target.value))} className={sel}>{Array.from({ length: 12 }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}</select>
            <input aria-label={t("dops.fpa.year")} type="number" value={year} onChange={(e) => setYear(Number(e.target.value))} className={`${inputCls} w-24`} />
          </>} />
        <DopsError err={err} onRetry={reload} />
        {!data && !err && <Loading rows={3} />}
        {data && (
          <>
            <div className="mb-2 flex flex-wrap gap-1.5">
              <Pill tone="mute">{t("dops.fpa.budget")}: {money(data.total.budget, cur)}</Pill>
              <Pill tone="mute">{t("dops.fpa.actual")}: {money(data.total.actual, cur)}</Pill>
              <Pill tone={data.total.variance > 0 ? "warn" : "ok"}>{t("dops.fpa.variance")}: {money(data.total.variance, cur)} ({data.total.variance_pct.toFixed(1)} %)</Pill>
              {data.unexplained > 0 && <Pill tone="bad">{t("dops.fpa.unexplained", { n: data.unexplained })}</Pill>}
              {(data.hidden ?? 0) > 0 && <Pill tone="mute">{t("dops.fpa.hidden", { n: data.hidden ?? 0 })}</Pill>}
            </div>
            {data.lines.length === 0 ? <Empty>{t("dops.fpa.empty")}</Empty> : (
              <div className="overflow-x-auto rounded-[10px] border border-line">
                <table className="w-full text-[13px]"><thead className="bg-panel2 text-left text-[12px] text-mute"><tr>
                  <th className="px-3 py-2">{t("dops.fpa.category")}</th><th className="px-3 py-2 text-right">{t("dops.fpa.budget")}</th><th className="px-3 py-2 text-right">{t("dops.fpa.actual")}</th><th className="px-3 py-2 text-right">{t("dops.fpa.variance")}</th><th className="px-3 py-2">{t("dops.fpa.why")}</th></tr></thead>
                  <tbody>{data.lines.map((l) => (
                    <tr key={`${l.office_id}:${l.category}`} className="border-t border-line align-top" data-testid="dops-fpa-line">
                      <td className="px-3 py-2">{l.category}</td>
                      <td className="px-3 py-2 text-right">{money(l.budget)}</td><td className="px-3 py-2 text-right">{money(l.actual)}</td>
                      <td className="px-3 py-2 text-right">{l.no_budget ? t("dops.fpa.noBudget") : `${money(l.variance ?? 0)} (${(l.variance_pct ?? 0).toFixed(1)} %)`}</td>
                      <td className="px-3 py-2 text-[12.5px]">
                        {l.explanation ? <span>{l.explanation.text} <em className="text-mute">({l.explanation.sources.map((s) => s.ref).join(", ")})</em></span>
                          : l.unexplained ? <button type="button" className={btnGhost} onClick={() => setEx({ office: l.office_id, category: l.category, text: "", source: "" })}>{t("dops.fpa.explain")}</button> : <span className="text-mute">—</span>}
                      </td>
                    </tr>))}</tbody></table>
              </div>
            )}
          </>
        )}
      </section>
      {ex && (
        <Card className="grid gap-2.5" testid="dops-fpa-explain">
          <p className="text-[13px] font-semibold text-ink">{t("dops.fpa.explainTitle", { category: ex.category })}</p>
          <Field label={t("dops.fpa.text")}><textarea rows={3} value={ex.text} onChange={(e) => setEx({ ...ex, text: e.target.value })} className={inputCls} /></Field>
          <Field label={t("dops.fpa.source")} hint={t("dops.fpa.sourceHint")}><input value={ex.source} onChange={(e) => setEx({ ...ex, source: e.target.value })} className={inputCls} /></Field>
          <div className="flex gap-2">
            <button type="button" className={btnPrimary} disabled={!ex.text.trim() || !ex.source.trim() || act.busy} onClick={() => act.run(async () => { await deptopsApi.explain(ex.office, year, month, ex.category, ex.text, [{ kind: "file", ref: ex.source }]); setEx(null); reload(); })}>{t("dops.save")}</button>
            <button type="button" className={btnGhost} onClick={() => setEx(null)}>{t("dops.cancel")}</button>
          </div>
        </Card>
      )}
      <section>
        <PanelHead title={t("dops.fpa.actualsTitle")} hint={t("dops.fpa.actualsHint")} />
        <Card className="flex flex-wrap items-end gap-2.5">
          <Field label={t("dops.fpa.category")}><input value={act2.category} onChange={(e) => setAct({ ...act2, category: e.target.value })} className={inputCls} /></Field>
          <Field label={t("dops.fpa.actual")}><input type="number" value={act2.amount} onChange={(e) => setAct({ ...act2, amount: e.target.value })} className={`${inputCls} w-32`} /></Field>
          <Field label={t("dops.fpa.source")} hint={t("dops.fpa.sourceHint")}><input value={act2.source} onChange={(e) => setAct({ ...act2, source: e.target.value })} className={inputCls} /></Field>
          <button type="button" className={btnPrimary} disabled={!act2.category.trim() || !act2.source.trim() || act2.amount === "" || act.busy} onClick={() => act.run(async () => { await deptopsApi.putActuals(officeId, year, month, [{ category: act2.category, amount: Number(act2.amount), source: { kind: "ledger", ref: act2.source } }]); setAct({ category: "", amount: "", source: "" }); reload(); })}>{t("dops.save")}</button>
        </Card>
        <DopsError err={act.err} />
      </section>
    </div>
  );
}
