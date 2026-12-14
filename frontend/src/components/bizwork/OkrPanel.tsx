"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { fmtDateTime } from "@/lib/i18n";
import { bizworkApi, type Checkin, type KeyResult, type ObjectiveView, type Source } from "@/lib/bizworkApi";
import { confidenceKey, krProgressLabel, parseAmount } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad } from "./shared";

const SOURCES = ["manual", "outcome", "usage", "drive_cell", "connector"] as const;
const OUTCOME_METRICS = ["unattended_pct", "exception_pct", "rework_pct", "on_time_pct", "cycle_median_hours", "cases", "done"];
const USAGE_METRICS = ["tasks_done", "active_agents"];
const CONF_TONE = { green: "ok", yellow: "warn", red: "bad" } as const;

/** «Objetivos y resultados clave»: each result has a number, a target and where the number comes from; the data is read
 *  with the permissions of whoever looks, and a person who cannot read the source does not see its value. */
export function OkrPanel({ officeId, company = false }: { officeId: string; company?: boolean }) {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => bizworkApi.okr(company ? undefined : officeId), [officeId, company]);
  const act = useAction();
  const [obj, setObj] = useState({ title: "", period: "" });
  const [openKr, setOpenKr] = useState("");
  const [addKr, setAddKr] = useState("");

  const addObjective = () => act.run(async () => { await bizworkApi.createObjective({ office_id: company ? undefined : officeId, title: obj.title, period: obj.period }); setObj({ title: "", period: "" }); reload(); });
  const close = (o: ObjectiveView) => act.run(async () => { await bizworkApi.closeObjective(o.id); reload(); });

  return (
    <div className="grid gap-4" data-testid="bz-okr">
      <PanelHead title={t("bz.okr.title")} help="okr" hint={t("bz.okr.hint")} actions={data ? <Pill tone={data.fresh_pct >= 80 ? "ok" : "warn"}>{t("bz.okr.fresh", { pct: Math.round(data.fresh_pct) })}</Pill> : undefined} />
      <ErrorNote err={err} onRetry={reload} />
      {!data && !err && <Loading rows={3} />}
      {data && data.objectives.length === 0 && <Empty>{t("bz.okr.empty")}</Empty>}
      {data?.objectives.map((o) => (
        <Card key={o.id} testid="bz-okr-objective" className="grid gap-2.5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0"><h3 className="text-[14px] font-semibold text-ink">{o.title}</h3><p className="text-[12px] text-mute">{o.period}{o.office_name ? ` · ${o.office_name}` : ""}</p></div>
            <div className="flex flex-wrap items-center gap-1.5">
              {o.at_risk > 0 && <Pill tone="bad">{t("bz.okr.atRisk", { n: o.at_risk })}</Pill>}
              {o.stale > 0 && <Pill tone="warn">{t("bz.okr.stale", { n: o.stale })}</Pill>}
              <Pill tone={o.status === "closed" ? "mute" : "info"}>{o.status === "closed" ? t("bz.okr.closed", { score: o.score != null ? Math.round(o.score * 100) : 0 }) : `${Math.round(o.progress * 100)} %`}</Pill>
            </div>
          </div>
          <Bar value={o.progress} />
          <ul className="grid gap-2">
            {o.key_results.map((k) => (
              <li key={k.id}>
                <KeyResultRow k={k} open={openKr === k.id} onToggle={() => setOpenKr(openKr === k.id ? "" : k.id)} onChanged={reload} closed={o.status === "closed"} />
              </li>
            ))}
          </ul>
          {o.status !== "closed" && (
            <div className="flex flex-wrap gap-2">
              <button type="button" className={btnGhost} onClick={() => setAddKr(addKr === o.id ? "" : o.id)}>{t("bz.okr.addKr")}</button>
              <button type="button" className={btnGhost} disabled={act.busy} onClick={() => close(o)}>{t("bz.okr.close")}</button>
            </div>
          )}
          {addKr === o.id && <NewKr objectiveId={o.id} onDone={() => { setAddKr(""); reload(); }} />}
        </Card>
      ))}
      <ErrorNote err={act.err} />
      <Card className="grid gap-2.5" testid="bz-okr-form">
        <h3 className="text-[13px] font-semibold text-ink">{t("bz.okr.new")}</h3>
        <div className="grid gap-2.5 sm:grid-cols-3">
          <div className="sm:col-span-2"><Field label={t("bz.okr.objective")}><input value={obj.title} onChange={(e) => setObj({ ...obj, title: e.target.value })} placeholder={t("bz.okr.objective.ph")} className={inputCls} /></Field></div>
          <Field label={t("bz.okr.period")}><input value={obj.period} onChange={(e) => setObj({ ...obj, period: e.target.value })} placeholder="2027-T1" className={inputCls} /></Field>
        </div>
        <div><button type="button" data-testid="bz-okr-add" className={btnPrimary} disabled={!obj.title.trim() || !obj.period.trim() || act.busy} onClick={addObjective}>{t("bz.okr.add")}</button></div>
      </Card>
    </div>
  );
}

function Bar({ value }: { value: number }) {
  const w = Math.max(0, Math.min(1, value)) * 100;
  return <div className="h-1.5 overflow-hidden rounded-full bg-panel2" role="progressbar" aria-valuenow={Math.round(w)} aria-valuemin={0} aria-valuemax={100}><div className="h-full bg-accent" style={{ width: `${w}%` }} /></div>;
}

function KeyResultRow({ k, open, onToggle, onChanged, closed }: { k: KeyResult; open: boolean; onToggle: () => void; onChanged: () => void; closed: boolean }) {
  const { t } = useT();
  const act = useAction();
  const [form, setForm] = useState({ value: "", confidence: "green", comment: "" });
  const hist = useLoad<{ checkins: Checkin[] } | null>(() => (open ? bizworkApi.krHistory(k.id) : Promise.resolve(null)), [open, k.id, k.last_checkin]);
  const fromSource = k.source.kind !== "manual" && k.source.kind !== "";
  const send = () => act.run(async () => {
    const v = parseAmount(form.value);
    await bizworkApi.checkin(k.id, { value: v ?? undefined, confidence: form.confidence, comment: form.comment || undefined });
    setForm({ value: "", confidence: "green", comment: "" }); onChanged();
  });
  return (
    <div data-testid="bz-okr-kr" className="rounded-lg border border-line bg-panel2/50 px-3 py-2">
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex w-full flex-wrap items-center justify-between gap-2 text-left">
        <span className="min-w-0 text-[13px] font-medium text-ink">{k.title}</span>
        <span className="flex flex-wrap items-center gap-1.5 text-[12px]">
          {k.value_hidden ? <Pill tone="mute">{t("bz.okr.hidden")}</Pill> : <span className="text-ink2">{k.current} / {k.target}{k.unit ? ` ${k.unit}` : ""}</span>}
          <span className="font-semibold text-ink">{krProgressLabel(k)}</span>
          {k.confidence && <Pill tone={CONF_TONE[k.confidence]}>{t(confidenceKey(k.confidence))}</Pill>}
          {k.stale && <Pill tone="warn">{t("bz.okr.noData")}</Pill>}
        </span>
      </button>
      {open && (
        <div className="mt-2 grid gap-2">
          <p className="text-[12px] text-mute">{t("bz.okr.source")}: {t(`bz.okr.src.${k.source.kind || "manual"}`)}{k.source.ref ? ` · ${k.source.ref}` : ""}{k.source.cell ? ` · ${k.source.cell}` : ""}</p>
          {k.value_hidden && <p className="text-[12.5px] text-amber-800">{t("bz.okr.hiddenWhy")}</p>}
          {!k.value_hidden && !closed && (
            <div className="grid gap-2 sm:grid-cols-4">
              <Field label={t("bz.okr.value")} hint={fromSource ? t("bz.okr.valueAuto") : undefined}><input value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} inputMode="decimal" className={inputCls} data-testid="bz-okr-value" /></Field>
              <Field label={t("bz.okr.confidence")}><select value={form.confidence} onChange={(e) => setForm({ ...form, confidence: e.target.value })} className={inputCls}>{["green", "yellow", "red"].map((c) => <option key={c} value={c}>{t(confidenceKey(c))}</option>)}</select></Field>
              <div className="sm:col-span-2"><Field label={t("bz.okr.comment")}><input value={form.comment} onChange={(e) => setForm({ ...form, comment: e.target.value })} className={inputCls} /></Field></div>
              <div><button type="button" data-testid="bz-okr-checkin" className={btnPrimary} disabled={act.busy || (!fromSource && !form.value.trim())} onClick={send}>{t("bz.okr.checkin")}</button></div>
            </div>
          )}
          <ErrorNote err={act.err} />
          {(hist.data?.checkins?.length ?? 0) > 0 && (
            <ul className="grid gap-0.5 text-[12px] text-ink2" data-testid="bz-okr-history">
              {hist.data!.checkins.map((c) => <li key={c.id}>{fmtDateTime(c.at)} · {c.value != null ? c.value : "—"} · {t(confidenceKey(c.confidence))}{c.comment ? ` · ${c.comment}` : ""}</li>)}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function NewKr({ objectiveId, onDone }: { objectiveId: string; onDone: () => void }) {
  const { t } = useT();
  const act = useAction();
  const [f, setF] = useState({ title: "", metric: "", unit: "", start: "0", target: "", kind: "manual", ref: "", office: "", cell: "", sheet: "", query: "" });
  const num = (s: string) => parseAmount(s) ?? 0;
  const src = (): Source => {
    switch (f.kind) {
      case "outcome": case "usage": return { kind: f.kind, ref: f.ref, query: f.office || undefined };
      case "drive_cell": return { kind: f.kind, ref: f.ref, sheet: f.sheet || undefined, cell: f.cell };
      case "connector": return { kind: f.kind, ref: f.ref, query: f.query };
      default: return { kind: "manual" };
    }
  };
  const save = () => act.run(async () => { await bizworkApi.createKR({ objective_id: objectiveId, title: f.title, metric: f.metric || f.title, unit: f.unit || undefined, start: num(f.start), target: num(f.target), source: src() }); onDone(); });
  const metrics = f.kind === "outcome" ? OUTCOME_METRICS : USAGE_METRICS;
  return (
    <div className="grid gap-2.5 rounded-lg border border-line p-3" data-testid="bz-okr-kr-form">
      <div className="grid gap-2.5 sm:grid-cols-4">
        <div className="sm:col-span-2"><Field label={t("bz.okr.kr.title")}><input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} className={inputCls} /></Field></div>
        <Field label={t("bz.okr.kr.start")}><input value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} inputMode="decimal" className={inputCls} /></Field>
        <Field label={t("bz.okr.kr.target")}><input value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} inputMode="decimal" className={inputCls} /></Field>
        <Field label={t("bz.okr.kr.unit")}><input value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })} placeholder="%" className={inputCls} /></Field>
        <Field label={t("bz.okr.source")}><select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value, ref: "" })} className={inputCls}>{SOURCES.map((s) => <option key={s} value={s}>{t(`bz.okr.src.${s}`)}</option>)}</select></Field>
        {(f.kind === "outcome" || f.kind === "usage") && <>
          <Field label={t("bz.okr.kr.metric")}><select value={f.ref} onChange={(e) => setF({ ...f, ref: e.target.value })} className={inputCls}><option value="">—</option>{metrics.map((m) => <option key={m} value={m}>{t(`bz.okr.metric.${m}`)}</option>)}</select></Field>
        </>}
        {f.kind === "drive_cell" && <>
          <Field label={t("bz.okr.kr.file")}><input value={f.ref} onChange={(e) => setF({ ...f, ref: e.target.value })} placeholder="/Ventas/metas.xlsx" className={inputCls} /></Field>
          <Field label={t("bz.okr.kr.cell")}><input value={f.cell} onChange={(e) => setF({ ...f, cell: e.target.value })} placeholder="B7" className={inputCls} /></Field>
        </>}
        {f.kind === "connector" && <>
          <Field label={t("bz.okr.kr.connection")}><input value={f.ref} onChange={(e) => setF({ ...f, ref: e.target.value })} className={inputCls} /></Field>
          <div className="sm:col-span-2"><Field label={t("bz.okr.kr.query")} hint={t("bz.okr.kr.queryHint")}><input value={f.query} onChange={(e) => setF({ ...f, query: e.target.value })} className={inputCls} /></Field></div>
        </>}
      </div>
      <div className="flex gap-2"><button type="button" data-testid="bz-okr-kr-save" className={btnPrimary} disabled={!f.title.trim() || !f.target.trim() || act.busy} onClick={save}>{t("bz.okr.kr.add")}</button></div>
      <ErrorNote err={act.err} />
    </div>
  );
}
