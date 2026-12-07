"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { toastError } from "@/lib/errors";
import { personQuotaApi } from "@/lib/personQuotaApi";
import { noticeOf, type QuotaMine } from "@/lib/personQuotaLogic";

/**
 * One discreet line above the chat box, only when the person is close to their monthly quota (80%) or has used it up.
 * Nothing is shown otherwise: no permanent counter. At 100% new messages do not start; what already runs continues,
 * and "Pedir más a mi responsable" lands in the leader's "Te necesitan".
 */
export function QuotaLine() {
  const { t } = useT();
  const [q, setQ] = useState<QuotaMine | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { personQuotaApi.mine().then(setQ).catch(() => setQ(null)); }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 45_000);
    window.addEventListener("focus", load);
    return () => { clearInterval(timer); window.removeEventListener("focus", load); };
  }, [load]);

  const notice = noticeOf(q);
  if (!q || !notice) return null;
  const ask = async () => {
    setBusy(true);
    try { await personQuotaApi.ask(); setQ({ ...q, asked: true }); } catch (e) { toastError(e); }
    setBusy(false);
  };
  return (
    <div data-testid="quota-line" data-state={notice} role="status"
      className={`mb-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-[10px] border px-3 py-2 text-[12.5px] ${notice === "over" ? "border-err/40 bg-err/5 text-ink" : "border-line bg-panel2 text-ink2"}`}>
      <span className="min-w-0 flex-1 basis-56">{t(notice === "over" ? "quota.line.over" : "quota.line.near")}</span>
      {notice === "over" && (q.asked
        ? <span data-testid="quota-asked" className="text-mute">{t("quota.line.asked")}</span>
        : <button type="button" disabled={busy} onClick={ask} data-testid="quota-ask"
            className="min-h-9 rounded-[10px] border border-accent px-3 text-[12.5px] font-medium text-accent hover:bg-accent/5 disabled:opacity-50">{t("quota.line.ask")}</button>)}
    </div>
  );
}
