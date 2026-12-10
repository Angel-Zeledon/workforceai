"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { PII_MODES, piiModeApi, type PiiMode, type PiiModeView } from "@/lib/piiModeApi";
import { btnPrimary, inputCls } from "../org/shared";

/** Personal data of a department: what its agents do with tax IDs, national IDs and bank accounts. The administration of
 *  the platform and compliance change it; the leader of the department sees it and can ask for a change. */
export function PiiModeControl({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [view, setView] = useState<PiiModeView | null>(null);
  const [pick, setPick] = useState<PiiMode>("mask");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(() => {
    piiModeApi.get(officeId).then((v) => { setView(v); setPick(v.mode); setError(null); })
      .catch((e) => setError(errorText(e, { fallbackKey: "pii.err.load" })));
  }, [officeId]);
  useEffect(load, [load]);

  if (!view) return error ? <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div> : null;

  const edit = view.can_change || view.can_request;
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setError(null); setDone(null);
    try { await fn(); setDone(ok); load(); } catch (e) { setError(errorText(e, { fallbackKey: "pii.err.save" })); } finally { setBusy(false); }
  };

  return (
    <fieldset className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid="pii-mode">
      <legend className="px-1 text-[13px] font-semibold text-ink">{t("pii.title")}</legend>
      <p className="text-[12.5px] leading-snug text-mute">{t("pii.intro")}</p>
      <div className="grid gap-1.5">
        {PII_MODES.map((m) => (
          <label key={m} className={`flex items-start gap-2 rounded-lg border px-3 py-2 ${pick === m ? "border-[#0A66C2] bg-panel2/60" : "border-line"} ${edit ? "cursor-pointer" : ""}`}>
            <input type="radio" name={`pii-${officeId}`} value={m} checked={pick === m} disabled={!edit || busy} onChange={() => { setPick(m); setDone(null); }} className="mt-1" />
            <span>
              <span className="block text-[13px] font-semibold text-ink">{t(`pii.mode.${m}`)}{view.mode === m ? ` · ${t("pii.current")}` : ""}</span>
              <span className="block text-[12px] leading-snug text-mute">{t(`pii.mode.${m}.help`)}</span>
            </span>
          </label>
        ))}
      </div>
      {view.can_change ? (
        <div><button type="button" data-testid="pii-save" disabled={busy || pick === view.mode} className={btnPrimary} onClick={() => void act(() => piiModeApi.set(officeId, pick), t("pii.saved"))}>{busy ? t("rules.saving") : t("pii.save")}</button></div>
      ) : view.can_request ? (
        <div className="grid gap-2">
          <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} aria-label={t("pii.reason")} placeholder={t("pii.reason")} className={inputCls} />
          <div><button type="button" data-testid="pii-request" disabled={busy || pick === view.mode} className={btnPrimary} onClick={() => void act(() => piiModeApi.request(officeId, pick, note), t("pii.requested"))}>{t("pii.request")}</button></div>
          <p className="text-[11.5px] text-mute">{t("pii.requestHelp")}</p>
        </div>
      ) : null}
      {view.updated_at && <p className="text-[11.5px] text-mute">{t("pii.last", { when: fmtDateTime(view.updated_at) })}</p>}
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
      {done && <div role="status" className="text-[12.5px] font-semibold text-emerald-700">{done}</div>}
    </fieldset>
  );
}
