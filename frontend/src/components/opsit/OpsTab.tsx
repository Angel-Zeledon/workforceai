"use client";
import Link from "next/link";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { opsitApi, type FormDef, type MetricsView, type Sop } from "@/lib/opsitApi";
import { canClose, cleanValues, metricKey, metricText, metricTrend, parseRows, validityKey, validityTone, type Finding } from "@/lib/opsitLogic";
import type { DeptOffice } from "@/lib/departmentHomeLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Card, Findings, Loaded, Pill, PersonSelect, dayOf, useLoad } from "./ui";

const SUBS = ["proc", "forms", "counts", "metrics"] as const;
type Sub = (typeof SUBS)[number];

/** «Operaciones» of «Mi departamento»: procedures with a review date, guided forms (S&OP, counts, carta porte, customs file),
 *  count patterns by zone and shift, and the success metrics of the area. The server decides who sees what. */
export function OpsTab({ office }: { office: DeptOffice }) {
  const { t } = useT();
  const [sub, setSub] = useState<Sub>("proc");
  return (
    <div className="grid gap-3" data-testid="dept-ops">
      <div className="flex flex-wrap items-center gap-2">
        {SUBS.map((k) => (
          <button key={k} type="button" onClick={() => setSub(k)} data-testid={`ops-sub-${k}`}
            className={`min-h-9 rounded-full border px-3 text-[12.5px] font-semibold ${sub === k ? "border-accent bg-accent-soft text-accent" : "border-line text-ink2"}`}>{t(`oi.ops.${k}`)}</button>
        ))}
        <Link href="/campo" className={`${btnGhost} ml-auto`} data-testid="ops-field-link">{t("oi.ops.fieldLink")}</Link>
      </div>
      {sub === "proc" && <Procedures dept={office.id} />}
      {sub === "forms" && <Forms dept={office.id} />}
      {sub === "counts" && <Counts dept={office.id} />}
      {sub === "metrics" && <Metrics dept={office.id} />}
    </div>
  );
}

function Procedures({ dept }: { dept: string }) {
  const { t, locale } = useT();
  const s = useLoad(() => opsitApi.sops(dept), [dept]);
  const v = useLoad(() => opsitApi.validity(dept), [dept]);
  const [err, setErr] = useState<unknown>(null);
  const [open, setOpen] = useState<Sop | null>(null);
  const [owner, setOwner] = useState("");
  const [review, setReview] = useState("");
  const [ack, setAck] = useState(false);
  const [docKey, setDocKey] = useState("");

  async function onFile(f: File | undefined) {
    if (!f) return;
    setErr(null);
    try { setOpen(await opsitApi.importSop(dept, f)); s.reload(); } catch (e) { setErr(e); }
  }
  async function publish() {
    if (!open) return;
    setErr(null);
    try { await opsitApi.publishSop(open.id, { owner_id: owner, review_by: review, ack_safety: ack }); setOpen(null); s.reload(); v.reload(); } catch (e) { setErr(e); }
  }
  async function registerDoc() {
    setErr(null);
    try { await opsitApi.setValidity({ key: docKey, dept, owner_id: owner, review_by: review }); setDocKey(""); v.reload(); } catch (e) { setErr(e); }
  }

  return (
    <div className="grid gap-3">
      <Card title={t("oi.sop.title")} help="sopCurrent" hint={t("oi.sop.hint")} testid="ops-sops">
        <label className={`${btnPrimary} justify-self-start`}>{t("oi.sop.import")}
          <input type="file" className="sr-only" accept=".docx,.xlsx,.pdf,.txt,.csv,.md" onChange={(e) => void onFile(e.target.files?.[0])} data-testid="ops-sop-file" />
        </label>
        <ErrorNote err={err} />
        <Loaded s={s}>{(d) => (d.sops.length === 0 ? <p className="text-[13px] text-mute">{t("oi.sop.none")}</p> : (
          <ul className="grid gap-1.5">
            {d.sops.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line px-2 py-1.5 text-[13px]">
                <span className="min-w-0"><strong>{p.title}</strong> · v{p.version} · {t("oi.sop.steps", { n: p.steps.length })}</span>
                <span className="flex items-center gap-2">
                  {p.status === "published" ? <Pill tone={validityTone(p.validity ?? "none")}>{t(validityKey(p.validity ?? "none"))}{p.review_by ? ` · ${dayOf(p.review_by, locale)}` : ""}</Pill> : <Pill tone="mute">{t("oi.sop.draft")}</Pill>}
                  {p.status !== "published" && <button type="button" className={btnGhost} onClick={() => setOpen(p)}>{t("oi.sop.review")}</button>}
                </span>
              </li>
            ))}
          </ul>
        ))}</Loaded>
      </Card>
      {open && (
        <Card title={t("oi.sop.publishTitle", { name: open.title })} hint={t("oi.sop.publishHint")} testid="ops-sop-publish">
          <ol className="grid gap-1 text-[13px]">{open.steps.map((st) => <li key={st.n}>{st.n}. {st.safety ? <strong className="text-err">{t("oi.field.safetyStep")} </strong> : null}{st.text}{st.owner ? ` · ${st.owner}` : ""}</li>)}</ol>
          <PersonSelect label={t("oi.sop.owner")} value={owner} onChange={setOwner} />
          <input className={inputCls} type="date" value={review} onChange={(e) => setReview(e.target.value)} aria-label={t("oi.sop.reviewBy")} />
          {open.has_safety && <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />{t("oi.sop.ackSafety")}</label>}
          <div className="flex gap-2"><button type="button" className={btnPrimary} onClick={() => void publish()}>{t("oi.sop.publish")}</button><button type="button" className={btnGhost} onClick={() => setOpen(null)}>{t("oi.cancel")}</button></div>
        </Card>
      )}
      <Card title={t("oi.val.title")} hint={t("oi.val.hint")} testid="ops-validity">
        <Loaded s={v}>{(d) => (
          <>
            {d.documents.map((x) => (
              <div key={x.key} className="flex flex-wrap items-center justify-between gap-2 text-[13px]">
                <span className="min-w-0 truncate">{x.name}{x.owner_name ? ` · ${x.owner_name}` : ""}</span>
                <Pill tone={validityTone(x.state)}>{t(validityKey(x.state))} · {dayOf(x.review_by, locale)}</Pill>
              </div>
            ))}
            <div className="grid gap-2 sm:grid-cols-3">
              <input className={inputCls} placeholder={t("oi.val.path")} value={docKey} onChange={(e) => setDocKey(e.target.value)} />
              <PersonSelect label={t("oi.sop.owner")} value={owner} onChange={setOwner} />
              <input className={inputCls} type="date" value={review} onChange={(e) => setReview(e.target.value)} />
            </div>
            <button type="button" className={`${btnGhost} justify-self-start`} disabled={!docKey || !owner || !review} onClick={() => void registerDoc()}>{t("oi.val.register")}</button>
          </>
        )}</Loaded>
      </Card>
    </div>
  );
}

function Forms({ dept }: { dept: string }) {
  const { t, locale } = useT();
  const f = useLoad(() => opsitApi.forms(), []);
  const [form, setForm] = useState<FormDef | null>(null);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [table, setTable] = useState("");
  const [fs, setFs] = useState<Finding[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [saved, setSaved] = useState("");
  const lang = (l: { es: string; en: string; pt: string }) => (locale.startsWith("pt") ? l.pt : locale.startsWith("en") ? l.en : l.es);

  const payload = () => ({ form: form!.id, dept, values: cleanValues(vals), rows: parseRows(table) });
  async function check() { setErr(null); try { setFs((await opsitApi.formCheck(payload())).findings); } catch (e) { setErr(e); } }
  async function save(close: boolean) {
    setErr(null); setSaved("");
    try { const r = await opsitApi.formSave({ ...payload(), close }); setFs(r.findings); setSaved(r.status); } catch (e) { setErr(e); }
  }

  return (
    <div className="grid gap-3">
      <Loaded s={f}>{(d) => (
        <div className="flex flex-wrap gap-2">
          {d.forms.map((x) => <button key={x.id} type="button" className={`${btnGhost} ${form?.id === x.id ? "border-accent text-accent" : ""}`} onClick={() => { setForm(x); setVals({}); setTable(""); setFs([]); setSaved(""); }} data-testid={`ops-form-${x.id}`}>{lang(x.title)}</button>)}
        </div>
      )}</Loaded>
      {form && (
        <Card title={lang(form.title)} hint={lang(form.intro)} testid="ops-form">
          <div className="grid gap-2 sm:grid-cols-2">
            {form.fields.map((fl) => (
              <label key={fl.key} className={`grid gap-0.5 text-[12px] text-mute ${fl.type === "long" ? "sm:col-span-2" : ""}`}>{lang(fl.label)}{fl.required ? " *" : ""}
                {fl.type === "long" ? <textarea className={inputCls} value={vals[fl.key] ?? ""} onChange={(e) => setVals({ ...vals, [fl.key]: e.target.value })} />
                  : fl.type === "yesno" ? <select className={inputCls} value={vals[fl.key] ?? ""} onChange={(e) => setVals({ ...vals, [fl.key]: e.target.value })}><option value="" /><option value="si">{t("oi.yes")}</option><option value="no">{t("oi.no")}</option></select>
                  : fl.type === "select" ? <select className={inputCls} value={vals[fl.key] ?? ""} onChange={(e) => setVals({ ...vals, [fl.key]: e.target.value })}><option value="" />{fl.options?.map((o) => <option key={o} value={o}>{o}</option>)}</select>
                  : <input className={inputCls} type={fl.type === "date" ? "date" : "text"} inputMode={fl.type === "number" ? "decimal" : undefined} value={vals[fl.key] ?? ""} onChange={(e) => setVals({ ...vals, [fl.key]: e.target.value })} />}
              </label>
            ))}
          </div>
          {form.table && (
            <label className="grid gap-0.5 text-[12px] text-mute">{t("oi.form.table", { cols: form.table.map((c) => lang(c.label)).join(" · ") })}
              <textarea className={`${inputCls} min-h-24 font-mono text-[12.5px]`} value={table} onChange={(e) => setTable(e.target.value)} data-testid="ops-form-table" />
            </label>
          )}
          <Findings list={fs} labels={Object.fromEntries([...form.fields, ...(form.table ?? [])].map((x) => [x.key, lang(x.label)]))} />
          <ErrorNote err={err} />
          {saved && <p role="status" className="text-[13px] text-accent">{t(saved === "closed" ? "oi.form.closed" : "oi.form.saved")}</p>}
          <div className="flex flex-wrap gap-2">
            <button type="button" className={btnGhost} onClick={() => void check()} data-testid="ops-form-check">{t("oi.form.check")}</button>
            <button type="button" className={btnGhost} onClick={() => void save(false)}>{t("oi.form.save")}</button>
            <button type="button" className={btnPrimary} disabled={fs.length > 0 && !canClose(fs)} onClick={() => void save(true)}>{t("oi.form.close")}</button>
          </div>
        </Card>
      )}
    </div>
  );
}

function Counts({ dept }: { dept: string }) {
  const { t } = useT();
  const p = useLoad(() => opsitApi.patterns(dept), [dept]);
  const c = useLoad(() => opsitApi.captures(dept), [dept]);
  const [rec, setRec] = useState<Awaited<ReturnType<typeof opsitApi.reconcile>> | null>(null);
  const [err, setErr] = useState<unknown>(null);
  return (
    <div className="grid gap-3">
      <Card title={t("oi.cnt.patterns")} hint={t("oi.cnt.patternsHint")} testid="ops-patterns">
        <Loaded s={p}>{(d) => (d.patterns.length === 0 ? <p className="text-[13px] text-mute">{t("oi.cnt.noPatterns")}</p> : (
          <ul className="grid gap-1 text-[13px]">{d.patterns.map((x) => <li key={x.kind + x.value}>{t(`oi.cnt.p.${x.kind}`, { v: x.value, rate: Math.round(x.rate * 100), base: Math.round(x.base * 100) })}</li>)}</ul>
        ))}</Loaded>
      </Card>
      <Card title={t("oi.cnt.recent")} hint={t("oi.cnt.recentHint")} testid="ops-counts">
        <ErrorNote err={err} />
        <Loaded s={c}>{(d) => d.captures.filter((x) => x.status === "confirmed" && x.kind === "count_sheet").slice(0, 10).map((x) => (
          <div key={x.id} className="flex items-center justify-between gap-2 text-[13px]">
            <span>{new Date(x.created_at).toLocaleDateString()} · {t("oi.cnt.lines", { n: x.rows.length })}</span>
            <button type="button" className={btnGhost} onClick={() => opsitApi.reconcile(x.id, 2).then(setRec).catch(setErr)}>{t("oi.cnt.reconcile")}</button>
            <button type="button" className={btnGhost} onClick={() => opsitApi.downloadCapture(x.id).catch(setErr)}>CSV</button>
          </div>
        ))}</Loaded>
        {rec && (
          <div className="rounded-md bg-panel2 p-2 text-[13px]" data-testid="ops-reconcile">
            <p>{t("oi.cnt.summary", { n: rec.compared, out: rec.outside, acc: Math.round(rec.accuracy * 100) })}</p>
            <p className="text-mute">{t("oi.cnt.noAdjust")}</p>
            {rec.lines.filter((l) => l.outside).map((l) => <p key={l.item + l.zone}>{l.item}{l.zone ? ` (${l.zone})` : ""}: {l.system} → {l.counted}</p>)}
            {rec.anomalies.map((a) => <p key={a} className="text-amber-800">{a.startsWith("duplicate") ? t("oi.cnt.a.duplicate") : t(`oi.cnt.a.${a.split(":")[0]}`)}</p>)}
          </div>
        )}
      </Card>
    </div>
  );
}

export function MetricsPanel({ load }: { load: () => Promise<MetricsView> }) {
  const { t, locale } = useT();
  const s = useLoad(load, []);
  return (
    <Card title={t("oi.m.title")} hint={t("oi.m.hint")} testid="oi-metrics">
      <Loaded s={s}>{(d) => (
        <div className="grid gap-2 sm:grid-cols-2">
          {d.items.map((m) => {
            const tr = metricTrend(m);
            return (
              <div key={m.key} className="rounded-md border border-line p-2">
                <p className="text-[12px] text-mute">{t(metricKey(m.key))}</p>
                <p className="text-[18px] font-semibold text-ink">{metricText(m, locale)}</p>
                <p className="text-[11.5px] text-mute">{t("oi.m.baseline", { v: metricText({ value: m.baseline, unit: m.unit }, locale) })}{tr ? ` · ${t(tr === "better" ? "oi.m.better" : "oi.m.worse")}` : ""}</p>
              </div>
            );
          })}
        </div>
      )}</Loaded>
    </Card>
  );
}

function Metrics({ dept }: { dept: string }) { return <MetricsPanel load={() => opsitApi.metricsOps(dept)} />; }
