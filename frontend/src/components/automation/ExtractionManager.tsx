"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { officesApi } from "@/lib/officesApi";
import type { OfficeView } from "@/lib/officesLogic";
import { extractionsApi, type Extraction, type ExRun, type ExField } from "@/lib/automationApi";
import { EXTRACTION_TYPES, INVOICE_FIELDS, failKey, issueKey, runStatusKey } from "@/lib/automationLogic";

// «Extraer a una hoja»: a leader tells the department's folder what to read from each new file (an invoice: supplier, tax id,
// date, total, tax) and where to put it. The log shows every file (ok / needs review / failed) with the quote each value came
// from; what is in doubt waits in the review queue for a person to correct and approve. Self-contained page body.

const input = "w-full rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent";
const primary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const ghost = "rounded-md border border-line-strong px-2.5 py-1 text-[12.5px] font-medium text-ink2 hover:bg-panel2 disabled:opacity-60";

export function ExtractionManager() {
  const { t } = useT();
  const [offices, setOffices] = useState<OfficeView[]>([]);
  const [office, setOffice] = useState("");
  const [list, setList] = useState<Extraction[]>([]);
  const [sel, setSel] = useState<Extraction | null>(null);
  const [creating, setCreating] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => { officesApi.list().then((r) => { const led = r.offices.filter((o) => o.can_manage && !o.general); setOffices(led); if (led[0]) setOffice(led[0].id); }).catch(() => undefined); }, []);
  const load = useCallback(() => {
    if (!office) return;
    extractionsApi.list(office).then((r) => setList(r.extractions)).catch((e) => setErr(errorText(e, { fallbackKey: "auto.ex.err.load" })));
  }, [office]);
  useEffect(() => { setSel(null); setErr(""); load(); }, [load]);

  if (offices.length === 0) return <div className="p-6 text-[13px] text-ink2">{t("auto.ex.noOffice")}</div>;
  const o = offices.find((x) => x.id === office);
  return (
    <div className="mx-auto max-w-[980px] p-6" data-testid="extractions">
      <h1 className="mb-1 text-[20px] font-semibold text-ink">{t("auto.ex.title")} <ConceptHelp id="watchedFolder" className="ml-1.5" /></h1>
      <p className="mb-4 text-[13px] text-ink2">{t("auto.ex.intro")}</p>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <select className="rounded-md border border-line-strong bg-panel px-2 py-1.5 text-[13px]" value={office} onChange={(e) => setOffice(e.target.value)} aria-label={t("auto.ex.office")}>
          {offices.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
        </select>
        <button className={primary} onClick={() => setCreating(true)}>{t("auto.ex.new")}</button>
      </div>
      {err && <div role="alert" className="mb-3 text-[13px] text-danger">{err}</div>}
      {creating && o && <NewExtraction office={o} onDone={() => { setCreating(false); load(); }} onCancel={() => setCreating(false)} />}
      <div className="grid gap-4 md:grid-cols-[260px_1fr]">
        <ul className="space-y-2">
          {list.length === 0 && <li className="text-[13px] text-ink2">{t("auto.ex.empty")}</li>}
          {list.map((x) => (
            <li key={x.id}><button onClick={() => setSel(x)} className={`w-full rounded-[10px] border p-3 text-left text-[13px] ${sel?.id === x.id ? "border-accent bg-accent/5" : "border-line-strong bg-panel"}`}>
              <div className="font-semibold text-ink">{x.name}</div>
              <div className="text-[12px] text-ink2">{x.folder_path}</div>
              {!x.enabled && <div className="text-[11.5px] text-ink2">{t("auto.ex.off")}</div>}
            </button></li>
          ))}
        </ul>
        {sel && <Detail key={sel.id} ex={sel} onChanged={(e) => { setSel(e); load(); }} onDeleted={() => { setSel(null); load(); }} />}
      </div>
    </div>
  );
}

function NewExtraction({ office, onDone, onCancel }: { office: OfficeView; onDone: () => void; onCancel: () => void }) {
  const { t } = useT();
  const base = office.folder_path ?? `/Offices/${office.name}`;
  const [name, setName] = useState("");
  const [folder, setFolder] = useState(`${base}/Facturas`);
  const [xlsx, setXlsx] = useState(`${base}/Facturas extraídas.xlsx`);
  const [fields, setFields] = useState<ExField[]>(INVOICE_FIELDS.map((f) => ({ ...f })));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const setF = (i: number, p: Partial<ExField>) => setFields(fields.map((f, j) => (j === i ? { ...f, ...p } : f)));
  async function save() {
    setBusy(true); setErr("");
    try { await extractionsApi.create(office.id, { name: name.trim(), folder_path: folder.trim(), fields, target: { xlsx_path: xlsx.trim() } }); onDone(); }
    catch (e) { setErr(errorText(e, { fallbackKey: "auto.ex.err.save" })); } finally { setBusy(false); }
  }
  return (
    <div className="mb-4 rounded-[10px] border border-line-strong bg-panel p-4">
      <label className="mb-2 block text-[12.5px] text-ink2">{t("auto.ex.name")}<input className={`${input} mt-1`} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} /></label>
      <label className="mb-2 block text-[12.5px] text-ink2">{t("auto.ex.folder")}<input className={`${input} mt-1`} value={folder} onChange={(e) => setFolder(e.target.value)} /></label>
      <label className="mb-3 block text-[12.5px] text-ink2">{t("auto.ex.sheet")}<input className={`${input} mt-1`} value={xlsx} onChange={(e) => setXlsx(e.target.value)} /></label>
      <div className="mb-1 text-[12.5px] font-medium text-ink">{t("auto.ex.fields")}</div>
      {fields.map((f, i) => (
        <div key={f.key} className="mb-1.5 grid grid-cols-[1fr_140px_auto_auto] items-center gap-2">
          <input className={input} value={f.label} onChange={(e) => setF(i, { label: e.target.value })} aria-label={t("auto.fb.label")} />
          <select className={input} value={f.type} onChange={(e) => setF(i, { type: e.target.value })}>{EXTRACTION_TYPES.map((k) => <option key={k} value={k}>{t(`auto.ex.type.${k}`)}</option>)}</select>
          <label className="flex items-center gap-1 text-[12px] text-ink2"><input type="checkbox" checked={f.required} onChange={(e) => setF(i, { required: e.target.checked })} />{t("auto.fb.required")}</label>
          <button className={ghost} onClick={() => setFields(fields.filter((_, j) => j !== i))} aria-label={t("auto.ex.removeField")}>×</button>
        </div>
      ))}
      {err && <div role="alert" className="mt-2 text-[12.5px] text-danger">{err}</div>}
      <div className="mt-3 flex gap-2"><button className={primary} disabled={busy || !name.trim() || fields.length === 0} onClick={save}>{t("auto.ex.create")}</button><button className={ghost} onClick={onCancel}>{t("auto.form.cancel")}</button></div>
    </div>
  );
}

function Detail({ ex, onChanged, onDeleted }: { ex: Extraction; onChanged: (e: Extraction) => void; onDeleted: () => void }) {
  const { t } = useT();
  const [runs, setRuns] = useState<ExRun[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [filter, setFilter] = useState("");
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    extractionsApi.runs(ex.id, filter).then((r) => { setRuns(r.runs); setCounts(r.counts ?? {}); }).catch((e) => setErr(errorText(e, { fallbackKey: "auto.ex.err.load" })));
  }, [ex.id, filter]);
  useEffect(load, [load]);
  useEffect(() => { const id = window.setInterval(load, 15000); return () => window.clearInterval(id); }, [load]);
  const act = async (fn: () => Promise<unknown>) => { setErr(""); try { await fn(); load(); } catch (e) { setErr(errorText(e, { fallbackKey: "auto.ex.err.save" })); } };

  return (
    <div className="rounded-[10px] border border-line-strong bg-panel p-4" data-testid="extraction-detail">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="text-[15px] font-semibold text-ink">{ex.name}</span>
        <button className={ghost} onClick={() => act(async () => onChanged(await extractionsApi.patch(ex.id, { enabled: !ex.enabled })))}>{ex.enabled ? t("auto.ex.pause") : t("auto.ex.resume")}</button>
        <button className={ghost} onClick={() => { if (window.confirm(t("auto.ex.confirmDelete"))) void act(async () => { await extractionsApi.remove(ex.id); onDeleted(); }); }}>{t("auto.tasks.delete")}</button>
      </div>
      <div className="mb-3 flex flex-wrap gap-3 text-[12.5px] text-ink2">
        {["queued", "ok", "review", "failed", "rejected"].map((s) => <button key={s} className={`underline-offset-2 hover:underline ${filter === s ? "font-semibold text-ink" : ""}`} onClick={() => setFilter(filter === s ? "" : s)}>{t(runStatusKey(s))}: {counts[s] ?? 0}</button>)}
      </div>
      {err && <div role="alert" className="mb-2 text-[12.5px] text-danger">{err}</div>}
      {runs.length === 0 ? <div className="text-[13px] text-ink2">{t("auto.ex.noRuns")}</div> :
        <ul className="space-y-2">{runs.map((r) => <RunRow key={r.id} run={r} ex={ex} onReview={(approve, values) => act(() => extractionsApi.review(ex.id, r.id, approve, values))} onRetry={() => act(() => extractionsApi.retry(ex.id, r.id))} />)}</ul>}
    </div>
  );
}

function RunRow({ run, ex, onReview, onRetry }: { run: ExRun; ex: Extraction; onReview: (approve: boolean, values: Record<string, string>) => void; onRetry: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(run.status === "review");
  const [vals, setVals] = useState<Record<string, string>>(() => Object.fromEntries(run.values.map((v) => [v.key, v.value])));
  return (
    <li className="rounded-md border border-line p-2.5 text-[12.5px]">
      <div className="flex flex-wrap items-center gap-2">
        <button className="font-medium text-ink hover:underline" onClick={() => setOpen(!open)}>{run.path.split("/").pop()}</button>
        <span className="rounded-full bg-panel2 px-2 py-0.5 text-[11.5px] text-ink2">{t(runStatusKey(run.status))}</span>
        {run.status === "failed" && <><span className="text-danger">{t(failKey(run.reason))}</span><button className={ghost} onClick={onRetry}>{t("auto.ex.retry")}</button></>}
      </div>
      {open && run.values.length > 0 && (
        <table className="mt-2 w-full text-left">
          <thead><tr className="text-ink2"><th className="pr-2 font-medium">{t("auto.ex.col.field")}</th><th className="pr-2 font-medium">{t("auto.ex.col.value")}</th><th className="pr-2 font-medium">{t("auto.ex.col.conf")}</th><th className="font-medium">{t("auto.ex.col.cite")}</th></tr></thead>
          <tbody>{run.values.map((v) => (
            <tr key={v.key} className="align-top">
              <td className="pr-2 py-1">{ex.fields.find((f) => f.key === v.key)?.label ?? v.key}</td>
              <td className="pr-2 py-1">{run.status === "review" ? <input className={`${input} py-1 ${v.issue ? "border-danger" : ""}`} value={vals[v.key] ?? ""} onChange={(e) => setVals({ ...vals, [v.key]: e.target.value })} /> : v.value}
                {v.issue && <div className="text-[11.5px] text-danger">{t(issueKey(v.issue))}</div>}</td>
              <td className="pr-2 py-1">{Math.round(v.confidence * 100)}%</td>
              <td className="py-1 text-ink2">{v.quote ? t("auto.ex.page", { n: v.page ?? 1 }) + " · “" + v.quote + "”" : "—"}</td>
            </tr>))}</tbody>
        </table>)}
      {run.status === "review" && <div className="mt-2 flex gap-2"><button className={primary} onClick={() => onReview(true, vals)}>{t("auto.ex.approve")}</button><button className={ghost} onClick={() => onReview(false, {})}>{t("auto.ex.reject")}</button></div>}
    </li>
  );
}
