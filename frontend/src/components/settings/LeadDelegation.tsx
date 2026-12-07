"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { officesApi } from "@/lib/officesApi";
import { NO_DELEGATION, type LeadDelegation as Delegation } from "@/lib/officesLogic";
import { Loading } from "../ui";

/** Ajustes → Líderes de departamento: what the direction lets each responsible do by themselves, in their own
 *  department only. Everything is off until an owner or administrator turns it on; the server decides and audits. */
export function LeadDelegation() {
  const { t } = useT();
  const [d, setD] = useState<Delegation | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { officesApi.delegation().then(setD).catch((e) => { setD(NO_DELEGATION); setErr(errorText(e, { fallbackKey: "deleg.err.load" })); }); }, []);
  if (!d) return <div className="mx-auto max-w-3xl px-4 py-4 sm:px-6 sm:py-6"><Loading rows={2} /></div>;
  const set = async (patch: Partial<Delegation>) => {
    setBusy(true); setErr("");
    try { setD(await officesApi.setDelegation({ ...d, ...patch })); } catch (e) { setErr(errorText(e, { fallbackKey: "deleg.err.save" })); } finally { setBusy(false); }
  };
  const rows: { key: keyof Delegation; title: string; body: string }[] = [
    { key: "leads_invite", title: t("deleg.invite.title"), body: t("deleg.invite.body") },
    { key: "leads_hire", title: t("deleg.hire.title"), body: t("deleg.hire.body") },
  ];
  return (
    <div data-testid="lead-delegation" className="mx-auto max-w-3xl space-y-4 px-4 py-4 sm:px-6 sm:py-6">
      <p className="text-[13px] leading-relaxed text-mute">{t("deleg.intro")}</p>
      <ul className="divide-y divide-line rounded-[10px] border border-line bg-panel">
        {rows.map((r) => (
          <li key={r.key} className="flex items-start gap-3 px-4 py-3.5">
            <span className="min-w-0 flex-1">
              <span className="block text-[13.5px] font-semibold text-ink">{r.title}</span>
              <span className="mt-0.5 block text-[12.5px] leading-snug text-mute">{r.body}</span>
            </span>
            <button type="button" role="switch" aria-checked={d[r.key]} aria-label={r.title} disabled={busy} data-testid={`deleg-${r.key}`} onClick={() => set({ [r.key]: !d[r.key] })}
              className={`relative mt-0.5 h-6 w-11 shrink-0 rounded-full transition disabled:opacity-60 ${d[r.key] ? "bg-accent" : "bg-line-strong"}`}>
              <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${d[r.key] ? "left-[22px]" : "left-0.5"}`} />
            </button>
          </li>
        ))}
      </ul>
      <p className="text-[12px] text-mute">{t("deleg.limits")}</p>
      {err && <p role="alert" data-testid="deleg-error" className="text-[12.5px] font-semibold text-err">{err}</p>}
    </div>
  );
}
