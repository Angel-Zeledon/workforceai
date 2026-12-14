"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useRef, useState } from "react";
import { trOrKey, useT } from "@/lib/i18n";
import { argVars, codeKey } from "@/lib/serverText";
import { errorText } from "@/lib/errors";
import { docTemplatesApi, glossaryApi } from "@/lib/docTemplatesApi";
import {
  COUNTRIES, STATUS_KEY, mappingIssues, parseUses, parseWords, serverMessage, setColumn, setField, sizeLabel, uploadProblem, visibleTerms,
  type CheckResult, type DocTemplate, type GlossaryPack, type GlossaryTerm, type GlossaryView, type Mapping, type TemplateVersion,
} from "@/lib/docTemplatesLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

/** «Plantillas y glosario» of a department (Mi departamento › Carpetas): the model files its agents fill, and its own words. */
export function DeptTemplates({ officeId, general = false }: { officeId: string; general?: boolean }) {
  return (
    <div className="grid gap-5" data-testid="dept-templates">
      <TemplatesPanel scope="office" refId={officeId} />
      <GlossaryPanel scope={general ? "company" : "office"} refId={general ? "" : officeId} />
    </div>
  );
}

function useFail() {
  const { t } = useT();
  return (e: unknown) => serverMessage(e) || errorText(e, {}) || t("dtp.err.generic");
}

export function TemplatesPanel({ scope, refId }: { scope: "office" | "person"; refId: string }) {
  const { t } = useT();
  const fail = useFail();
  const [items, setItems] = useState<DocTemplate[] | null>(null);
  const [open, setOpen] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [uses, setUses] = useState("");
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try { setItems(await docTemplatesApi.list(scope, refId)); setError(""); } catch (e) { setItems([]); setError(fail(e)); }
  }, [scope, refId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); }, [load]);

  const pick = async (f: File | undefined) => {
    if (!f) return;
    const problem = uploadProblem(f.name, f.size);
    if (problem) { setError(t(problem)); return; }
    setBusy(true); setError("");
    try {
      const tpl = await docTemplatesApi.upload(f, { scope, ref: refId, name: name.trim() || f.name.replace(/\.[^.]+$/, ""), description: "", uses: parseUses(uses) });
      setName(""); setUses(""); await load(); setOpen(tpl.id);
    } catch (e) { setError(fail(e)); }
    setBusy(false);
    if (file.current) file.current.value = "";
  };

  return (
    <section className="grid gap-2" aria-label={t("dtp.title")} data-testid="templates-panel">
      <h2 className="text-[14px] font-semibold text-ink">{t("dtp.title")}</h2>
      <p className="text-[12.5px] text-mute">{t("dtp.hint")}</p>
      {error && <p role="alert" className="rounded-lg bg-red-500/10 px-2 py-1.5 text-[12px] text-red-700">{error}</p>}
      <div className="grid gap-2 rounded-[10px] border border-line p-3 sm:grid-cols-[1fr_1fr_auto]">
        <input className={inputCls} placeholder={t("dtp.name.ph")} value={name} onChange={(e) => setName(e.target.value)} aria-label={t("dtp.name")} />
        <input className={inputCls} placeholder={t("dtp.uses.ph")} value={uses} onChange={(e) => setUses(e.target.value)} aria-label={t("dtp.uses")} />
        <button type="button" disabled={busy} className={btnPrimary} onClick={() => file.current?.click()} data-testid="tpl-upload">{busy ? t("dtp.uploading") : t("dtp.upload")}</button>
        <input ref={file} type="file" hidden accept=".xlsx,.docx" onChange={(e) => void pick(e.target.files?.[0])} data-testid="tpl-file" />
      </div>
      {items === null ? <p className="text-[12.5px] text-mute">{t("dtp.loading")}</p> : !items.length ? <p className="text-[12.5px] text-mute">{t("dtp.empty")}</p> : (
        <ul className="grid gap-2">
          {items.map((x) => (
            <li key={x.id} className="rounded-[10px] border border-line" data-testid={`tpl-${x.id}`}>
              <button type="button" className="flex w-full items-center gap-2 px-3 py-2 text-left" onClick={() => setOpen(open === x.id ? "" : x.id)}>
                <span className="rounded bg-accent/10 px-1.5 py-0.5 text-[10.5px] font-semibold uppercase text-accent">{x.format}</span>
                <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink">{x.name}</span>
                <span className="text-[11px] text-mute">v{x.version} · {t(STATUS_KEY[x.status])}</span>
              </button>
              {open === x.id && <TemplateDetail t0={x} onChanged={load} onError={setError} />}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function TemplateDetail({ t0, onChanged, onError }: { t0: DocTemplate; onChanged: () => Promise<void>; onError: (m: string) => void }) {
  const { t } = useT();
  const fail = useFail();
  const [tpl, setTpl] = useState(t0);
  const [map, setMap] = useState<Mapping>(t0.mapping);
  const [uses, setUses] = useState(t0.uses.join(", "));
  const [versions, setVersions] = useState<TemplateVersion[] | null>(null);
  const [report, setReport] = useState<CheckResult | null>(null);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const write = tpl.can_write;
  const issues = mappingIssues(map);

  useEffect(() => { docTemplatesApi.versions(tpl.id).then(setVersions).catch(() => setVersions([])); }, [tpl.id, tpl.version]);

  const run = async (fn: () => Promise<DocTemplate | void>) => {
    setBusy(true); onError("");
    try { const r = await fn(); if (r) { setTpl(r); setMap(r.mapping); } await onChanged(); } catch (e) { onError(fail(e)); }
    setBusy(false);
  };
  const newVersion = (f: File | undefined) => {
    if (!f) return;
    const problem = uploadProblem(f.name, f.size);
    if (problem) { onError(t(problem)); return; }
    void run(() => docTemplatesApi.newVersion(tpl.id, f, ""));
    if (file.current) file.current.value = "";
  };
  const check = async () => {
    setBusy(true); onError("");
    try { setReport(await docTemplatesApi.check(tpl.id, {})); } catch (e) { onError(fail(e)); }
    setBusy(false);
  };

  const a = tpl.analysis;
  return (
    <div className="grid gap-3 border-t border-line px-3 py-3" data-testid="tpl-detail">
      {tpl.status === "draft" && <p className="rounded-lg bg-amber-500/10 px-2 py-1.5 text-[12px] text-amber-800">{t("dtp.draft")}</p>}
      {(a.warnings ?? []).map((w) => <p key={w} className="text-[12px] text-amber-800">{w}</p>)}

      {(map.sheets ?? []).map((s, si) => (
        <div key={s.sheet} className="grid gap-1">
          <p className="text-[12.5px] font-semibold text-ink">{t("dtp.sheet", { name: s.sheet, row: s.header_row })}</p>
          <table className="w-full text-[12px]">
            <thead><tr className="text-left text-mute"><th className="py-1 pr-2">{t("dtp.col")}</th><th className="pr-2">{t("dtp.field")}</th><th className="pr-2">{t("dtp.required")}</th></tr></thead>
            <tbody>
              {s.columns.map((c, ci) => (
                <tr key={c.col} className="border-t border-line">
                  <td className="py-1 pr-2">{c.col} · {c.header}</td>
                  <td className="pr-2"><input disabled={!write} className={inputCls} value={c.field ?? ""} placeholder={t("dtp.field.none")} onChange={(e) => setMap(setColumn(map, si, ci, { field: e.target.value }))} aria-label={t("dtp.field")} /></td>
                  <td className="pr-2"><input type="checkbox" disabled={!write || !c.field} checked={!!c.required} onChange={(e) => setMap(setColumn(map, si, ci, { required: e.target.checked }))} aria-label={t("dtp.required")} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {(map.fields ?? []).length > 0 && (
        <div className="grid gap-1">
          <p className="text-[12.5px] font-semibold text-ink">{t("dtp.fields")}</p>
          {(map.fields ?? []).map((f, i) => (
            <label key={`${f.kind}-${f.name}`} className="flex items-center gap-2 text-[12px]">
              <span className="min-w-0 flex-1 truncate">{f.label || f.name} <span className="text-mute">({f.kind})</span></span>
              <input type="checkbox" disabled={!write} checked={f.required} onChange={(e) => setMap(setField(map, i, { required: e.target.checked }))} aria-label={t("dtp.required")} />
            </label>
          ))}
        </div>
      )}
      {issues.map((k) => <p key={k} className="text-[12px] text-amber-800">{t(k)}</p>)}

      {write && (
        <div className="grid gap-2">
          <label className="grid gap-1 text-[12px] text-mute">{t("dtp.uses")}
            <input className={inputCls} value={uses} onChange={(e) => setUses(e.target.value)} placeholder={t("dtp.uses.ph")} />
          </label>
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy || issues.includes("dtp.issue.nothing")} className={btnPrimary} data-testid="tpl-confirm"
              onClick={() => void run(async () => { await docTemplatesApi.update(tpl.id, { uses: parseUses(uses) }); return docTemplatesApi.confirm(tpl.id, map); })}>{t("dtp.confirm")}</button>
            <button type="button" disabled={busy} className={btnGhost} onClick={() => file.current?.click()}>{t("dtp.newversion")}</button>
            <button type="button" disabled={busy} className={btnGhost} onClick={() => void check()}>{t("dtp.check")}</button>
            {tpl.status !== "retired"
              ? <button type="button" disabled={busy} className={btnGhost} onClick={() => void run(() => docTemplatesApi.update(tpl.id, { status: "retired" }))}>{t("dtp.retire")}</button>
              : <button type="button" disabled={busy} className={btnGhost} onClick={() => void run(() => docTemplatesApi.update(tpl.id, { status: "active" }))}>{t("dtp.reactivate")}</button>}
            <input ref={file} type="file" hidden accept=".xlsx,.docx" onChange={(e) => newVersion(e.target.files?.[0])} />
          </div>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-mute">
        <span>{tpl.file_name} · {sizeLabel(tpl.size)}</span>
        {tpl.uses.length > 0 && <span>{t("dtp.usedFor")}: {tpl.uses.join(", ")}</span>}
        <button type="button" className="text-accent hover:underline" onClick={() => void docTemplatesApi.download(tpl).catch((e) => onError(fail(e)))}>{t("dtp.download")}</button>
      </div>
      {report && (
        <div className="grid gap-1 rounded-lg border border-line p-2" data-testid="tpl-report">
          <p className="text-[12.5px] font-semibold text-ink">{report.ok ? t("dtp.report.ok") : t("dtp.report.bad", { n: report.errors })}</p>
          {report.items.map((it, i) => <p key={i} className={`text-[12px] ${it.level === "error" ? "text-red-700" : it.level === "warn" ? "text-amber-800" : "text-mute"}`}>{trOrKey(codeKey("dtp.item.", it.key || it.code), "dtp.item.unknown", argVars(it.args))}</p>)}
        </div>
      )}
      {versions && versions.length > 0 && (
        <details className="text-[12px]">
          <summary className="cursor-pointer text-mute">{t("dtp.versions", { n: versions.length })}</summary>
          <ul className="mt-1 grid gap-0.5">
            {versions.map((v) => (
              <li key={v.version} className="flex gap-2"><span>v{v.version}</span><span className="text-mute">{new Date(v.created_at).toLocaleDateString()}</span><span className="min-w-0 flex-1 truncate text-mute">{v.note ?? v.file_name}</span>
                <button type="button" className="text-accent hover:underline" onClick={() => void docTemplatesApi.download(tpl, v.version).catch((e) => onError(fail(e)))}>{t("dtp.download")}</button></li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export function GlossaryPanel({ scope, refId }: { scope: "office" | "company"; refId: string }) {
  const { t } = useT();
  const fail = useFail();
  const [view, setView] = useState<GlossaryView | null>(null);
  const [packs, setPacks] = useState<GlossaryPack[]>([]);
  const [q, setQ] = useState("");
  const [country, setCountry] = useState("");
  const [edit, setEdit] = useState<Partial<GlossaryTerm> | null>(null);
  const [words, setWords] = useState({ aliases: "", forbidden: "" });
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try { setView(await glossaryApi.get(scope, refId)); setError(""); } catch (e) { setView(null); setError(fail(e)); }
  }, [scope, refId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); glossaryApi.starters().then(setPacks).catch(() => setPacks([])); }, [load]);

  if (!view) return error ? <p role="alert" className="text-[12px] text-red-700">{error}</p> : null;
  const write = view.can_write;
  const terms = visibleTerms(view.terms, country, q);
  const go = async (fn: () => Promise<unknown>, ok = "") => {
    setError(""); setMsg("");
    try { await fn(); if (ok) setMsg(ok); await load(); } catch (e) { setError(fail(e)); }
  };
  const begin = (x: Partial<GlossaryTerm>) => { setEdit(x); setWords({ aliases: (x.aliases ?? []).join(", "), forbidden: (x.forbidden ?? []).join(", ") }); };

  return (
    <section className="grid gap-2" aria-label={t("gls.title")} data-testid="glossary-panel">
      <h2 className="text-[14px] font-semibold text-ink">{t("gls.title")} <ConceptHelp id="glossary" className="ml-1.5" /></h2>
      <p className="text-[12.5px] text-mute">{t("gls.hint")}</p>
      {error && <p role="alert" className="rounded-lg bg-red-500/10 px-2 py-1.5 text-[12px] text-red-700">{error}</p>}
      {msg && <p className="text-[12px] text-accent">{msg}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <input className={`${inputCls} max-w-[220px]`} placeholder={t("gls.search")} value={q} onChange={(e) => setQ(e.target.value)} aria-label={t("gls.search")} />
        <select className={inputCls + " max-w-[160px]"} value={country} onChange={(e) => setCountry(e.target.value)} aria-label={t("gls.country")}>
          <option value="">{t("gls.country.all")}</option>
          {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
        </select>
        {write && <button type="button" className={btnPrimary} onClick={() => begin({ country: "" })} data-testid="gls-add">{t("gls.add")}</button>}
        {write && <button type="button" className={btnGhost} onClick={() => file.current?.click()}>{t("gls.import")}</button>}
        <input ref={file} type="file" hidden accept=".xlsx,.csv" onChange={(e) => {
          const f = e.target.files?.[0]; if (!f) return;
          void go(async () => { const r = await glossaryApi.import(scope, refId, f); setMsg(t("gls.imported", { added: r.added, skipped: r.skipped })); }); e.target.value = "";
        }} />
      </div>
      {write && packs.length > 0 && (
        <details className="text-[12px]">
          <summary className="cursor-pointer text-mute">{t("gls.starters")}</summary>
          <ul className="mt-1 grid gap-1">
            {packs.map((p) => (
              <li key={p.id} className="flex items-center gap-2"><span className="min-w-0 flex-1 truncate">{p.name} <span className="text-mute">({p.count})</span></span>
                <button type="button" className={btnGhost} onClick={() => void go(async () => { const r = await glossaryApi.loadStarter(scope, refId, p.id); setMsg(t("gls.imported", { added: r.added, skipped: r.skipped })); })}>{t("gls.load")}</button></li>
            ))}
          </ul>
          <p className="mt-1 text-mute">{t("gls.starters.note")}</p>
        </details>
      )}
      {edit && (
        <form className="grid gap-2 rounded-[10px] border border-line p-3" onSubmit={(e) => {
          e.preventDefault();
          void go(async () => {
            await glossaryApi.save(scope, refId, { id: edit.id, term: edit.term ?? "", definition: edit.definition ?? "", country: edit.country ?? "", aliases: parseWords(words.aliases), forbidden: parseWords(words.forbidden) });
            setEdit(null);
          });
        }}>
          <input required className={inputCls} placeholder={t("gls.term")} value={edit.term ?? ""} onChange={(e) => setEdit({ ...edit, term: e.target.value })} />
          <textarea required className={inputCls} rows={2} placeholder={t("gls.definition")} value={edit.definition ?? ""} onChange={(e) => setEdit({ ...edit, definition: e.target.value })} />
          <input className={inputCls} placeholder={t("gls.aliases")} value={words.aliases} onChange={(e) => setWords({ ...words, aliases: e.target.value })} />
          <input className={inputCls} placeholder={t("gls.forbidden")} value={words.forbidden} onChange={(e) => setWords({ ...words, forbidden: e.target.value })} />
          <select className={inputCls} value={edit.country ?? ""} onChange={(e) => setEdit({ ...edit, country: e.target.value })} aria-label={t("gls.country")}>
            <option value="">{t("gls.country.every")}</option>
            {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
          </select>
          <div className="flex gap-2"><button type="submit" className={btnPrimary}>{t("gls.save")}</button><button type="button" className={btnGhost} onClick={() => setEdit(null)}>{t("gls.cancel")}</button></div>
        </form>
      )}
      {!terms.length ? <p className="text-[12.5px] text-mute">{t("gls.empty")}</p> : (
        <ul className="grid gap-1.5">
          {terms.map((x) => (
            <li key={x.id} className="rounded-[10px] border border-line px-3 py-2" data-testid={`gls-${x.id}`}>
              <div className="flex items-center gap-2">
                <span className="text-[13px] font-medium text-ink">{x.term}</span>
                {x.country && <span className="rounded bg-accent/10 px-1.5 text-[10.5px] text-accent">{x.country}</span>}
                {x.scope !== scope && <span className="text-[10.5px] text-mute">{t("gls.inherited")}</span>}
                <span className="flex-1" />
                {write && x.scope === scope && <button type="button" className="text-[12px] text-accent hover:underline" onClick={() => begin(x)}>{t("gls.edit")}</button>}
                {write && x.scope === scope && <button type="button" className="text-[12px] text-red-700 hover:underline" onClick={() => void go(() => glossaryApi.remove(scope, refId, x.id))}>{t("gls.delete")}</button>}
              </div>
              <p className="text-[12px] text-mute">{x.definition}</p>
              {x.aliases.length > 0 && <p className="text-[11.5px] text-mute">{t("gls.also")}: {x.aliases.join(", ")}</p>}
              {x.forbidden.length > 0 && <p className="text-[11.5px] text-red-700">{t("gls.notuse")}: {x.forbidden.join(", ")}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
