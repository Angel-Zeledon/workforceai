"use client";
import { useEffect, useState } from "react";
import { getLocale, useT } from "@/lib/i18n";
import { downloadWorkbook, fetchSheetMethod } from "@/lib/answerSourcesApi";
import type { SheetMethodResult } from "@/lib/answerSourcesLogic";

/**
 * The visible method of a spreadsheet: its calculations step by step in plain language, and the download of the workbook
 * WITH its formulas. Self-contained: give it the artifact id of the sheet.
 */
export function SheetMethod({ artifactId, version, testId = "sheet-method" }: { artifactId: string; version?: number; testId?: string }) {
  const { t } = useT();
  const [state, setState] = useState<{ kind: "loading" } | { kind: "ok"; m: SheetMethodResult } | { kind: "none" } | { kind: "error" }>({ kind: "loading" });
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    fetchSheetMethod(artifactId, getLocale(), version).then((m) => live && setState(m ? { kind: "ok", m } : { kind: "none" }), () => live && setState({ kind: "error" }));
    return () => { live = false; };
  }, [artifactId, version]);
  if (state.kind === "none" || state.kind === "loading") return null;
  if (state.kind === "error") return <p role="alert" className="mt-1.5 text-[11.5px] text-ink2">{t("sheetMethod.failed")}</p>;
  const m = state.m;
  const download = async () => {
    setBusy(true); setFailed(false);
    try {
      const { blob, name } = await downloadWorkbook(artifactId, version);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch { setFailed(true); } finally { setBusy(false); }
  };
  return (
    <div data-testid={testId} className="mt-1.5 space-y-1.5 border-t border-line pt-1.5 text-[11.5px] text-ink2">
      <div className="font-semibold text-ink">{t("sheetMethod.title")}</div>
      {m.steps.length === 0 ? <p className="text-mute">{t("sheetMethod.none")}</p> : (
        <>
          <p className="text-mute">{t("sheetMethod.intro")}</p>
          <ol className="ml-4 list-decimal space-y-0.5">
            {m.steps.map((s, i) => (
              <li key={`${s.sheet}-${s.cell}-${i}`} data-testid="sheet-method-step">
                <span className="text-ink">{s.label || t("sheetMethod.cell", { cell: s.cell })}</span>
                <span className="text-mute"> ({s.sheet} · {s.cell})</span>: {s.import ? t("sheetMethod.fromOther") : s.text}
                {s.value !== undefined && s.value !== null && s.value !== "" ? <span className="text-mute"> = {String(s.value)}</span> : null}
              </li>
            ))}
          </ol>
          <p className="text-mute">{t("sheetMethod.summary", { formulas: m.formulas, values: m.values })}{m.truncated ? ` ${t("sheetMethod.truncated")}` : ""}</p>
        </>
      )}
      <div>
        <button type="button" data-testid="sheet-method-download" disabled={busy} onClick={download} className="rounded-md border border-brand px-2.5 py-1 text-xs font-medium text-brand hover:bg-brand/5 disabled:opacity-50">{t("sheetMethod.download")}</button>
        <span className="ml-2 text-mute">{t("sheetMethod.downloadHint")}</span>
        {failed && <span role="alert" className="ml-2 text-ink2">{t("sheetMethod.failed")}</span>}
      </div>
    </div>
  );
}
