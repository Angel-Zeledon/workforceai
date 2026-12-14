"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { Btn } from "../ui";
import { ErrorLine, inputCls } from "../connections/shared";
import { exceptionalApi } from "@/lib/exceptionalApi";
import { DEFAULT_HOURS, approvalsNeeded, canSendKind, canSendRequest, deciderKey, isOpen, parseHours, stateKey, type ExceptionalCase } from "@/lib/exceptionalLogic";
import { errorText, reasonText } from "@/lib/errors";

const when = (iso?: string) => (iso ? new Date(iso).toLocaleString() : "");

/** Cumplimiento, Dirección de negocio and TI ask to read a private department (reason, department, duration; always
 *  read-only). The LEADER of that department decides from «Te necesitan»; an investigation (Cumplimiento only, it may be
 *  confidential) needs two people of Cumplimiento. */
export function ExceptionalAccess() {
  const { t } = useT();
  const [fns, setFns] = useState<string[] | null>(null);
  const [offices, setOffices] = useState<{ id: string; name: string }[]>([]);
  const [cases, setCases] = useState<ExceptionalCase[]>([]);
  const [office, setOffice] = useState("");
  const [reason, setReason] = useState("");
  const [hours, setHours] = useState(String(DEFAULT_HOURS));
  const [kind, setKind] = useState<"standard" | "investigation">("standard");
  const [confidential, setConfidential] = useState(false);
  const [basis, setBasis] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const compliance = !!fns?.includes("compliance");
  const asks = compliance || !!fns?.includes("business") || !!fns?.includes("platform");

  const load = useCallback(async () => {
    try {
      const f = await exceptionalApi.functions();
      setFns(f);
      if (f.includes("compliance") || f.includes("business") || f.includes("platform")) { setCases(await exceptionalApi.list()); setOffices(await exceptionalApi.offices()); }
    } catch (e) { setErr(errorText(e)); }
  }, [t]);
  useEffect(() => { void load(); }, [load]);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setErr(null);
    try { await fn(); await load(); } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  };
  const send = () => run(async () => {
    await exceptionalApi.request(office, reason.trim(), parseHours(hours) ?? DEFAULT_HOURS, kind === "investigation" ? { kind, confidential, legal_basis: confidential ? basis.trim() : "" } : {});
    setReason(""); setBasis(""); setConfidential(false);
  });

  if (fns && !asks) return <div className="p-6 text-sm text-mute" data-testid="xa-none">{t("func.xa.none")}</div>;
  return (
    <div className="mx-auto max-w-3xl space-y-5 p-4 sm:p-6" data-testid="exceptional-access">
      <header>
        <h2 className="font-display text-lg font-semibold">{t("func.xa.title")} <ConceptHelp id="breakGlass" className="ml-1.5" /></h2>
        <p className="mt-1 text-xs text-mute">{t("func.xa.body")}</p>
      </header>
      {asks && (
        <section className="space-y-2 rounded-xl border border-line bg-panel2 p-3" data-testid="xa-form">
          <h3 className="text-sm font-semibold">{t("func.xa.ask")}</h3>
          <select className={inputCls} aria-label={t("func.xa.office")} value={office} onChange={(e) => setOffice(e.target.value)} data-testid="xa-office">
            <option value="">{t("func.xa.pick")}</option>
            {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
          {offices.length === 0 && <p className="text-[11px] text-mute">{t("func.xa.noPrivate")}</p>}
          <textarea className={`${inputCls} min-h-[72px]`} aria-label={t("func.xa.reason")} placeholder={t("func.xa.reason")} maxLength={600} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="xa-reason" />
          <label className="flex items-center gap-2 text-xs text-ink2">{t("func.xa.hours")}
            <input className={`${inputCls} !w-24`} inputMode="numeric" value={hours} onChange={(e) => setHours(e.target.value)} data-testid="xa-hours" /></label>
          {compliance && (
            <label className="flex items-center gap-2 text-xs text-ink2">{t("func.xa.kind")}
              <select className={`${inputCls} !w-auto`} aria-label={t("func.xa.kind")} value={kind} onChange={(e) => { setKind(e.target.value as "standard" | "investigation"); if (e.target.value !== "investigation") setConfidential(false); }} data-testid="xa-kind">
                <option value="standard">{t("func.xa.kind.standard")}</option>
                <option value="investigation">{t("func.xa.kind.investigation")}</option>
              </select></label>
          )}
          {kind === "investigation" && (
            <div className="space-y-1.5">
              <label className="flex items-center gap-2 text-xs text-ink2"><input type="checkbox" checked={confidential} onChange={(e) => setConfidential(e.target.checked)} data-testid="xa-confidential" />{t("func.xa.confidential")}</label>
              {confidential && <textarea className={`${inputCls} min-h-[56px]`} aria-label={t("func.xa.basis")} placeholder={t("func.xa.basis")} maxLength={600} value={basis} onChange={(e) => setBasis(e.target.value)} data-testid="xa-basis" />}
            </div>
          )}
          <p className="text-[11px] text-mute">{t(kind === "investigation" ? "func.xa.note.investigation" : "func.xa.note")}</p>
          <Btn kind="primary" disabled={busy || !canSendRequest(office, reason, hours) || !canSendKind(kind, confidential, basis)} onClick={send} data-testid="xa-send">{t("func.xa.send")}</Btn>
        </section>
      )}
      <ErrorLine msg={err} />
      <ul className="divide-y divide-line rounded-xl border border-line" data-testid="xa-list">
        {cases.length === 0 && <li className="px-3 py-3 text-xs text-mute">{t("func.xa.empty")}</li>}
        {cases.map((c) => (
          <li key={c.id} className="space-y-0.5 px-3 py-2 text-xs" data-testid={`xa-case-${c.id}`} data-state={c.state}>
            <div className="flex flex-wrap items-center gap-2">
              <b className="text-[13px] text-ink">{c.office_name}</b>
              <span className="rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-semibold text-accent">{t(stateKey(c.state))}</span>
              {c.state === "active" && c.expires_at && <span className="text-mute">{t("func.xa.until", { when: when(c.expires_at) })}</span>}
              {c.confidential && <span className="rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2">{t("func.xa.confidential.badge")}</span>}
              {(compliance || c.state === "active") && isOpen(c) && c.state === "active" && <Btn kind="danger" disabled={busy} onClick={() => run(() => exceptionalApi.revoke(c.id))} data-testid={`xa-revoke-${c.id}`}>{t("func.xa.revoke")}</Btn>}
            </div>
            <p className="text-ink2">{reasonText(c.reason)}</p>
            <p className="text-mute">{t("func.xa.asked", { when: when(c.requested_at), hours: c.hours })} {t(deciderKey(c))}{c.state === "pending" && approvalsNeeded(c) > 1 ? ` ${t("func.xa.approvals", { n: c.approvals?.length ?? 0, total: approvalsNeeded(c) })}` : ""}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
