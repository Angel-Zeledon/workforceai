"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { triggersApi, type Trigger } from "@/lib/triggersApi";
import { folderUnder, watchTrigger } from "@/lib/finReportLogic";
import { btnDanger, btnPrimary, inputCls } from "../org/shared";

/** A watched folder for the month's invoices and statements: when a ZIP or XML lands in it, the department's assistant builds the
 * invoice register and says what needs a look. It uses the department's folder triggers: the same limits, audit and
 * approvals apply (what an agent does because of a file always waits for a person where it changes something). */
export function FinanceWatch({ officeId, officeFolder }: { officeId: string; officeFolder: string }) {
  const { t } = useT();
  const [items, setItems] = useState<Trigger[] | null>(null);
  const [inFolder, setInFolder] = useState("Facturas recibidas");
  const [outFolder, setOutFolder] = useState("Registros");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { const r = await triggersApi.list(officeId); setItems(r.triggers.filter((x) => x.kind === "folder" && x.name.startsWith("Registro de facturas"))); setErr(""); } catch (e) { setItems([]); setErr(errorText(e)); }
  }, [officeId]);
  useEffect(() => { void load(); }, [load]);

  const create = async () => {
    if (!officeFolder || !inFolder.trim()) { setErr(t("finwatch.err.folder")); return; }
    setBusy(true); setErr("");
    try {
      await triggersApi.create(officeId, watchTrigger(folderUnder(officeFolder, inFolder), folderUnder(officeFolder, outFolder)));
      await load();
    } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  };

  const remove = async (id: string) => {
    setBusy(true); setErr("");
    try { await triggersApi.remove(id); await load(); } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  };

  return (
    <section className="rounded-[10px] border border-line bg-panel p-4" data-testid="finance-watch">
      <h3 className="text-sm font-semibold text-ink">{t("finwatch.title")} <ConceptHelp id="cfdi" className="ml-1.5" /></h3>
      <p className="mt-1 text-xs text-muted">{t("finwatch.hint")}</p>
      {err && <p role="alert" className="mt-2 text-xs text-red-600">{err}</p>}
      <ul className="mt-3 grid gap-1.5">
        {(items ?? []).map((x) => (
          <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-[13px] text-ink">
            <span className="min-w-0 truncate">{t("finwatch.watching", { folder: x.folder_path ?? "" })}</span>
            <button type="button" className={btnDanger} disabled={busy} onClick={() => void remove(x.id)}>{t("finwatch.stop")}</button>
          </li>
        ))}
      </ul>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <label className="text-xs font-semibold text-ink">{t("finwatch.in")}
          <input className={`${inputCls} mt-1`} value={inFolder} onChange={(e) => setInFolder(e.target.value)} />
        </label>
        <label className="text-xs font-semibold text-ink">{t("finwatch.out")}
          <input className={`${inputCls} mt-1`} value={outFolder} onChange={(e) => setOutFolder(e.target.value)} />
        </label>
      </div>
      <button type="button" className={`${btnPrimary} mt-3`} disabled={busy || !officeFolder} onClick={() => void create()}>{t("finwatch.start")}</button>
    </section>
  );
}
