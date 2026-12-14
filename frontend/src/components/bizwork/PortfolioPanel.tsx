"use client";
import { useState } from "react";
import { trOrKey, useT } from "@/lib/i18n";
import { argVars, codeKey } from "@/lib/serverText";
import { bizworkApi, importPlan, type ImportedPlan, type StatusLine } from "@/lib/bizworkApi";
import { ragKey, sortLines, splitLines } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad } from "./shared";

const TONE = { green: "ok", amber: "warn", red: "bad", done: "mute" } as const;

/** «Portafolio y estatus semanal»: every project with its light (computed from the work, next to the one its owner
 *  declares), the risks, and what the committee has to decide this week. */
export function PortfolioPanel() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => bizworkApi.portfolio());
  const [open, setOpen] = useState("");
  const lines = sortLines(data?.lines ?? []);
  return (
    <div className="grid gap-5" data-testid="bz-portfolio">
      <PanelHead title={t("bz.pf.title")} hint={t("bz.pf.hint")} actions={data ? <Pill tone={data.on_time_pct >= 80 ? "ok" : "warn"}>{t("bz.pf.onTime", { pct: Math.round(data.on_time_pct) })}</Pill> : undefined} />
      <ErrorNote err={err} onRetry={reload} />
      {!data && !err && <Loading rows={4} />}
      {data && (
        <div className="flex flex-wrap gap-2">
          {(["red", "amber", "green", "done"] as const).map((k) => <Pill key={k} tone={TONE[k]}>{t(ragKey(k))}: {data.counts?.[k] ?? 0}</Pill>)}
          {data.mismatch_pct > 0 && <Pill tone="warn">{t("bz.pf.mismatch", { pct: Math.round(data.mismatch_pct) })}</Pill>}
        </div>
      )}
      {data && lines.length === 0 && <Empty>{t("bz.pf.empty")}</Empty>}
      <ul className="grid gap-2">
        {lines.map((l) => (
          <li key={l.project_id}>
            <Card testid="bz-pf-line" className="grid gap-2">
              <button type="button" onClick={() => setOpen(open === l.project_id ? "" : l.project_id)} aria-expanded={open === l.project_id} className="flex w-full flex-wrap items-center justify-between gap-2 text-left">
                <span className="min-w-0 text-[13.5px] font-medium text-ink">{l.name}</span>
                <span className="flex flex-wrap items-center gap-1.5">
                  <Pill tone={TONE[l.light]}>{t(ragKey(l.light))}</Pill>
                  {l.declared && l.mismatch && <Pill tone="warn">{t("bz.pf.says", { light: t(ragKey(l.declared.light)) })}</Pill>}
                  {l.no_update && <Pill tone="warn">{t("bz.pf.noUpdate")}</Pill>}
                  {l.changed && <Pill tone="info">{t("bz.pf.changed")}</Pill>}
                  <span className="text-[12px] text-mute">{Math.round(l.progress * 100)} %</span>
                </span>
              </button>
              {open === l.project_id && <Detail line={l} onSaved={reload} />}
            </Card>
          </li>
        ))}
      </ul>
      {data && data.decisions.length > 0 && (
        <Card testid="bz-pf-decisions"><h3 className="mb-1.5 text-[13px] font-semibold text-ink">{t("bz.pf.decisions")}</h3><ul className="list-disc pl-5 text-[13px] text-ink2">{(data.decision_items ?? []).map((d, i) => <li key={i}>{d.project}: {d.code ? trOrKey(codeKey("bz.pf.d.", d.code), "bz.pf.d.other", argVars(d.args)) : d.text}</li>)}</ul></Card>
      )}
      <PlanImport />
    </div>
  );
}

function Detail({ line, onSaved }: { line: StatusLine; onSaved: () => void }) {
  const { t } = useT();
  const act = useAction();
  const [f, setF] = useState({ light: line.declared?.light ?? (line.light === "done" ? "green" : line.light), done: line.declared?.done ?? "", next: line.declared?.next ?? "", risks: (line.declared?.risks ?? []).join("\n"), decisions: (line.declared?.decisions ?? []).join("\n") });
  const save = () => act.run(async () => { await bizworkApi.declare({ project_id: line.project_id, light: f.light, done: f.done, next: f.next, risks: splitLines(f.risks), decisions: splitLines(f.decisions) }); onSaved(); });
  return (
    <div className="grid gap-2.5 border-t border-line pt-2.5">
      {line.why_codes && line.why_codes.length > 0 && <p className="text-[12.5px] text-mute">{t("bz.pf.why")}: {line.why_codes.map((w) => trOrKey(codeKey("bz.pf.w.", w.code), "bz.pf.w.other", argVars(w.args))).join("; ")}</p>}
      <p className="text-[12.5px] font-semibold text-ink2">{t("bz.pf.declare")}</p>
      <div className="grid gap-2.5 sm:grid-cols-3">
        <Field label={t("bz.pf.light")}><select value={f.light} onChange={(e) => setF({ ...f, light: e.target.value })} className={inputCls}>{["green", "amber", "red"].map((k) => <option key={k} value={k}>{t(ragKey(k))}</option>)}</select></Field>
        <Field label={t("bz.pf.done")}><input value={f.done} onChange={(e) => setF({ ...f, done: e.target.value })} className={inputCls} /></Field>
        <Field label={t("bz.pf.next")}><input value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} className={inputCls} /></Field>
        <Field label={t("bz.pf.risks")} hint={t("bz.perLine")}><textarea rows={2} value={f.risks} onChange={(e) => setF({ ...f, risks: e.target.value })} className={inputCls} /></Field>
        <div className="sm:col-span-2"><Field label={t("bz.pf.decide")} hint={t("bz.perLine")}><textarea rows={2} value={f.decisions} onChange={(e) => setF({ ...f, decisions: e.target.value })} className={inputCls} /></Field></div>
      </div>
      <div><button type="button" data-testid="bz-pf-save" className={btnPrimary} disabled={act.busy} onClick={save}>{t("bz.pf.send")}</button></div>
      <ErrorNote err={act.err} />
    </div>
  );
}

function PlanImport() {
  const { t } = useT();
  const act = useAction();
  const [res, setRes] = useState<ImportedPlan | null>(null);
  const [asTemplate, setAsTemplate] = useState(true);
  const pick = (file?: File) => file && act.run(async () => setRes(await importPlan(file, asTemplate)));
  return (
    <Card className="grid gap-2.5" testid="bz-plan-import">
      <h3 className="text-[13px] font-semibold text-ink">{t("bz.plan.title")}</h3>
      <p className="text-[12.5px] text-mute">{t("bz.plan.hint")}</p>
      <label className="flex items-center gap-2 text-[12.5px] text-ink2"><input type="checkbox" checked={asTemplate} onChange={(e) => setAsTemplate(e.target.checked)} />{t("bz.plan.template")}</label>
      <div><label className={`${btnGhost} cursor-pointer`}>{t("bz.plan.choose")}<input type="file" accept=".xlsx,.csv,.xml" className="sr-only" data-testid="bz-plan-file" onChange={(e) => pick(e.target.files?.[0])} /></label></div>
      <ErrorNote err={act.err} />
      {res && (
        <div className="text-[12.5px] text-ink2" data-testid="bz-plan-result">
          <p className="font-semibold text-ink">{t("bz.plan.result", { name: res.plan.name || "—", n: res.plan.tasks.length, pct: res.progress })}</p>
          {res.template && <p className="text-emerald-700">{t("bz.plan.saved", { name: res.template.name })}</p>}
          {res.plan.warnings?.length > 0 && <ul className="mt-1 list-disc pl-5 text-amber-800">{res.plan.warnings.slice(0, 5).map((w, i) => <li key={i}>{w}</li>)}</ul>}
        </div>
      )}
    </Card>
  );
}
