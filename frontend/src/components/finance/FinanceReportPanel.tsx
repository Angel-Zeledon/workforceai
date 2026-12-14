"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { postFinanceReport } from "@/lib/finReportApi";
import {
  FIN_KINDS, MAP_FIELDS, buildForm, cleanAccount, columnLabels, decodeBase64, mappingFromPicks, nextStep, pendingKey, rolesFor,
  type FinKind, type FinMapping, type FinReportAnswer, type MapField,
} from "@/lib/finReportLogic";
import { btnPrimary, inputCls } from "../org/shared";

type Picks = Partial<Record<MapField, number | "">>;

/** The columns of a file: «this column is the date, this one the amount…». Used when a file is not recognized and to edit a
 * remembered mapping. `labels` are the headers (or «Columna N»). */
export function ColumnPicker({ labels, picks, onChange }: { labels: string[]; picks: Picks; onChange: (p: Picks) => void }) {
  const { t } = useT();
  return (
    <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2" data-testid="column-picker">
      {MAP_FIELDS.map((f) => (
        <label key={f} className="text-xs text-ink">{t(`finreport.field.${f}`)}
          <select className={`${inputCls} mt-1`} value={picks[f] ?? ""} onChange={(e) => onChange({ ...picks, [f]: e.target.value === "" ? "" : Number(e.target.value) })}>
            <option value="">{t("finreport.none")}</option>
            {labels.map((l, i) => <option key={i} value={i}>{l}</option>)}
          </select>
        </label>
      ))}
    </div>
  );
}

/** Self-contained: the person drops the files they already have (a ZIP of XML invoices, a bank statement, a ledger export,
 * a catalog or balanza XML), picks what to do and downloads the result. Everything is computed in code on the server; the
 * panel only shows it. When the columns of a file are not recognized, it asks once which column is which (and, with an
 * account, remembers it). With a department, a reconciliation can be kept so that a person reviews its suggestions. */
export function FinanceReportPanel({ officeId, onSaved }: { officeId?: string; onSaved?: (reviewId: string) => void }) {
  const { t } = useT();
  const [kind, setKind] = useState<FinKind>("cfdi_register");
  const [files, setFiles] = useState<Record<string, File[]>>({});
  const [mappings, setMappings] = useState<Record<string, FinMapping>>({});
  const [ask, setAsk] = useState<FinReportAnswer | null>(null);
  const [picks, setPicks] = useState<Picks>({});
  const [out, setOut] = useState<FinReportAnswer | null>(null);
  const [account, setAccount] = useState("");
  const [save, setSave] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const roles = rolesFor(kind);

  const run = async (m: Record<string, FinMapping>) => {
    const list = roles.flatMap((r) => (files[r] ?? []).map((file) => ({ role: r, file })));
    if (list.length === 0 || roles.some((r) => !(files[r]?.length))) { setErr(t("finreport.err.files")); return; }
    setBusy(true); setErr(""); setOut(null);
    try {
      const fd = buildForm(kind, list, {}, m);
      if (officeId) {
        fd.set("office", officeId);
        const acct = cleanAccount(account);
        if (acct) fd.set("account", acct);
        if (kind === "reconcile" && save) fd.set("save", "1");
      }
      const a = await postFinanceReport(fd);
      if (nextStep(a) === "mapping") { setAsk(a); setPicks({}); } else {
        setAsk(null); setOut(a);
        if (a.review_id) onSaved?.(a.review_id);
      }
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  const confirmMapping = () => {
    const m = mappingFromPicks(picks);
    if (!m || !ask?.role) { setErr(t("finreport.err.mapping")); return; }
    const next = { ...mappings, [ask.role]: m };
    setMappings(next);
    void run(next);
  };

  const download = (name: string, b64: string) => {
    const url = URL.createObjectURL(new Blob([decodeBase64(b64) as BlobPart]));
    const a = document.createElement("a");
    a.href = url; a.download = name; a.click();
    URL.revokeObjectURL(url);
  };

  const labels = ask ? columnLabels(ask.headers ?? [], Math.max(...(ask.preview ?? [[]]).map((r) => r.length), 0), (n) => t("finreport.column", { n })) : [];

  return (
    <section className="rounded-[10px] border border-line bg-panel p-4" data-testid="finreport-panel">
      <h3 className="text-sm font-semibold text-ink">{t("finreport.title")} <ConceptHelp id="journalEntries" className="ml-1.5" /></h3>
      <p className="mt-1 text-xs text-muted">{t("finreport.hint")}</p>
      <label className="mt-3 block text-xs font-semibold text-ink">{t("finreport.kind")}
        <select className={`${inputCls} mt-1`} value={kind} onChange={(e) => { setKind(e.target.value as FinKind); setFiles({}); setAsk(null); setOut(null); setErr(""); }}>
          {FIN_KINDS.map((k) => <option key={k} value={k}>{t(`finreport.kind.${k}`)}</option>)}
        </select>
      </label>
      {roles.map((r) => (
        <label key={r || "any"} className="mt-3 block text-xs font-semibold text-ink">{t(r ? `finreport.role.${r}` : "finreport.files")}
          <input type="file" multiple={!r} accept={r ? undefined : ".zip,.xml,.csv,.xlsx,.txt"} className="mt-1 block w-full text-xs" onChange={(e) => setFiles({ ...files, [r]: Array.from(e.target.files ?? []) })} />
        </label>
      ))}
      {officeId && kind === "reconcile" && (
        <div className="mt-3 grid gap-2">
          <label className="block text-xs font-semibold text-ink">{t("finreport.account")}
            <input className={`${inputCls} mt-1`} value={account} maxLength={80} placeholder={t("finreport.account.ph")} onChange={(e) => setAccount(e.target.value)} />
          </label>
          <label className="flex items-center gap-2 text-xs text-ink">
            <input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} />{t("finreport.save")}
          </label>
        </div>
      )}
      <button type="button" className={`${btnPrimary} mt-3`} disabled={busy} onClick={() => void run(mappings)}>{busy ? t("finreport.working") : t("finreport.run")}</button>
      {err && <p role="alert" className="mt-2 text-xs text-red-600">{err}</p>}

      {ask && (
        <div className="mt-4 rounded-[10px] border border-line p-3" data-testid="finreport-mapping">
          <p className="text-xs font-semibold text-ink">{t(`finreport.map.title.${ask.role === "ledger" ? "ledger" : "bank"}`)}</p>
          <p className="mt-1 text-xs text-muted">{t(officeId && account.trim() ? "finreport.map.hint" : "finreport.map.hint.once")}</p>
          <ColumnPicker labels={labels} picks={picks} onChange={setPicks} />
          <button type="button" className={`${btnPrimary} mt-3`} disabled={busy} onClick={confirmMapping}>{t("finreport.map.use")}</button>
        </div>
      )}

      {out && (
        <div className="mt-4" data-testid="finreport-result">
          <p className="text-sm text-ink">{out.summary}</p>
          {out.template_note && <p className="mt-1 text-xs text-muted">{out.template_note}</p>}
          {pendingKey(out.pending ?? 0) !== "" && <p className="mt-1 text-xs text-muted">{t("finreport.pending", { n: out.pending ?? 0 })}{out.review_id ? ` ${t("finreport.saved")}` : ""}</p>}
          {out.review_note && <p className="mt-1 text-xs text-muted">{out.review_note}</p>}
          {(out.warnings ?? []).length > 0 && <ul className="mt-2 list-disc pl-5 text-xs text-muted">{(out.warnings ?? []).slice(0, 8).map((w, i) => <li key={i}>{w}</li>)}</ul>}
          <div className="mt-3 flex flex-wrap gap-2">
            {(out.files ?? []).map((f) => <button key={f.name} type="button" className={btnPrimary} onClick={() => download(f.name, f.content_base64)}>{t("finreport.download", { name: f.name })}</button>)}
          </div>
        </div>
      )}
    </section>
  );
}
