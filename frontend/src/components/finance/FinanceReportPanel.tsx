"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { postFinanceReport } from "@/lib/finReportApi";
import {
  FIN_KINDS, MAP_FIELDS, buildForm, columnLabels, decodeBase64, mappingFromPicks, nextStep, pendingKey, rolesFor,
  type FinKind, type FinMapping, type FinReportAnswer, type MapField,
} from "@/lib/finReportLogic";
import { btnPrimary, inputCls } from "../org/shared";

/** Self-contained: the person drops the files they already have (a ZIP of XML invoices, a bank statement, a ledger export,
 * a catalog or balanza XML), picks what to do and downloads the result. Everything is computed in code on the server; the
 * panel only shows it. When the columns of a file are not recognized, it asks once which column is which. */
export function FinanceReportPanel() {
  const { t } = useT();
  const [kind, setKind] = useState<FinKind>("cfdi_register");
  const [files, setFiles] = useState<Record<string, File[]>>({});
  const [mappings, setMappings] = useState<Record<string, FinMapping>>({});
  const [ask, setAsk] = useState<FinReportAnswer | null>(null);
  const [picks, setPicks] = useState<Partial<Record<MapField, number | "">>>({});
  const [out, setOut] = useState<FinReportAnswer | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const roles = rolesFor(kind);

  const run = async (m: Record<string, FinMapping>) => {
    const list = roles.flatMap((r) => (files[r] ?? []).map((file) => ({ role: r, file })));
    if (list.length === 0 || roles.some((r) => !(files[r]?.length))) { setErr(t("finreport.err.files")); return; }
    setBusy(true); setErr(""); setOut(null);
    try {
      const a = await postFinanceReport(buildForm(kind, list, {}, m));
      if (nextStep(a) === "mapping") { setAsk(a); setPicks({}); } else { setAsk(null); setOut(a); }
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
      <h3 className="text-sm font-semibold text-ink">{t("finreport.title")}</h3>
      <p className="mt-1 text-xs text-muted">{t("finreport.hint")}</p>
      <label className="mt-3 block text-xs font-semibold text-ink">{t("finreport.kind")}
        <select className={`${inputCls} mt-1`} value={kind} onChange={(e) => { setKind(e.target.value as FinKind); setFiles({}); setAsk(null); setOut(null); setErr(""); }}>
          {FIN_KINDS.map((k) => <option key={k} value={k}>{t(`finreport.kind.${k}`)}</option>)}
        </select>
      </label>
      {roles.map((r) => (
        <label key={r || "any"} className="mt-3 block text-xs font-semibold text-ink">{t(r ? `finreport.role.${r}` : "finreport.files")}
          <input type="file" multiple={!r} className="mt-1 block w-full text-xs" onChange={(e) => setFiles({ ...files, [r]: Array.from(e.target.files ?? []) })} />
        </label>
      ))}
      <button type="button" className={`${btnPrimary} mt-3`} disabled={busy} onClick={() => void run(mappings)}>{busy ? t("finreport.working") : t("finreport.run")}</button>
      {err && <p role="alert" className="mt-2 text-xs text-red-600">{err}</p>}

      {ask && (
        <div className="mt-4 rounded-[10px] border border-line p-3" data-testid="finreport-mapping">
          <p className="text-xs font-semibold text-ink">{t(`finreport.map.title.${ask.role === "ledger" ? "ledger" : "bank"}`)}</p>
          <p className="mt-1 text-xs text-muted">{t("finreport.map.hint")}</p>
          <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
            {MAP_FIELDS.map((f) => (
              <label key={f} className="text-xs text-ink">{t(`finreport.field.${f}`)}
                <select className={`${inputCls} mt-1`} value={picks[f] ?? ""} onChange={(e) => setPicks({ ...picks, [f]: e.target.value === "" ? "" : Number(e.target.value) })}>
                  <option value="">{t("finreport.none")}</option>
                  {labels.map((l, i) => <option key={i} value={i}>{l}</option>)}
                </select>
              </label>
            ))}
          </div>
          <button type="button" className={`${btnPrimary} mt-3`} disabled={busy} onClick={confirmMapping}>{t("finreport.map.use")}</button>
        </div>
      )}

      {out && (
        <div className="mt-4" data-testid="finreport-result">
          <p className="text-sm text-ink">{out.summary}</p>
          {pendingKey(out.pending ?? 0) !== "" && <p className="mt-1 text-xs text-muted">{t("finreport.pending", { n: out.pending ?? 0 })}</p>}
          {(out.warnings ?? []).length > 0 && <ul className="mt-2 list-disc pl-5 text-xs text-muted">{(out.warnings ?? []).slice(0, 8).map((w, i) => <li key={i}>{w}</li>)}</ul>}
          <div className="mt-3 flex flex-wrap gap-2">
            {(out.files ?? []).map((f) => <button key={f.name} type="button" className={btnPrimary} onClick={() => download(f.name, f.content_base64)}>{t("finreport.download", { name: f.name })}</button>)}
          </div>
        </div>
      )}
    </section>
  );
}
