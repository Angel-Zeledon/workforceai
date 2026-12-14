"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { ApiError } from "@/lib/api";
import { officesApi } from "@/lib/officesApi";
import { m365Api } from "@/lib/m365Api";
import { canDownload, cleanOffices, diffInput, isTenantId, m365ErrorKey, needsProof, proofResultKey, setupSteps, toggleOffice, type M365View } from "@/lib/m365Logic";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

/**
 * Microsoft 365: the company's Microsoft directory (tenant), the Teams app, the four Office add-ins and which departments may use
 * them. People sign in with their own Microsoft account and keep their own permissions; the rules, budgets and audit are the app's.
 * Contract: backend/internal/api/m365.go. Only the platform function (TI) reaches it.
 */
export function M365Settings() {
  const { t } = useT();
  const [view, setView] = useState<M365View | null>(null);
  const [offices, setOffices] = useState<{ id: string; name: string }[]>([]);
  const [tenant, setTenant] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [allOffices, setAllOffices] = useState(true);
  const [picked, setPicked] = useState<string[]>([]);
  const [locale, setLocale] = useState<M365View["locale"]>("es");
  const [highRisk, setHighRisk] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [proofMsg, setProofMsg] = useState<string | null>(null);

  const apply = useCallback((v: M365View) => {
    setView(v); setTenant(v.tenant_id); setEnabled(v.bound ? v.enabled : true);
    setAllOffices(v.offices.length === 0); setPicked(v.offices); setLocale(v.locale); setHighRisk(v.high_risk_in_app);
  }, []);
  const load = useCallback(() => {
    m365Api.settings().then((v) => { apply(v); setError(null); }).catch((e) => setError(errorText(e, { fallbackKey: "m365.err.load" })));
    officesApi.list().then((r) => setOffices((r.offices ?? []).filter((o) => o.id !== "general").map((o) => ({ id: o.id, name: o.name })))).catch(() => setOffices([]));
  }, [apply]);
  useEffect(load, [load]);
  // Microsoft sends the browser back here with the result of the proof (?proof=ok|not_admin|wrong_tenant|taken|expired|failed).
  useEffect(() => {
    const r = new URLSearchParams(window.location.search).get("proof");
    setProofMsg(proofResultKey(r));
  }, []);

  const save = async () => {
    setError(null); setSaved(false);
    if (!isTenantId(tenant)) { setError(t("m365.err.tenant")); return; }
    setBusy(true);
    try {
      const body = diffInput(view, { tenant, enabled, allOffices, offices: cleanOffices(picked, offices.map((o) => o.id)), locale, highRisk });
      apply(await m365Api.save(body)); setSaved(true);
    } catch (e) {
      setError(e instanceof ApiError ? t(m365ErrorKey(e.status, e.code)) : errorText(e, { fallbackKey: "m365.err.save" }));
    } finally { setBusy(false); }
  };
  const disconnect = async () => {
    if (!window.confirm(t("m365.disconnect.confirm"))) return;
    setBusy(true);
    try { await m365Api.disconnect(); setTenant(""); load(); } catch (e) { setError(errorText(e, { fallbackKey: "m365.err.save" })); } finally { setBusy(false); }
  };
  const prove = async () => {
    setError(null); setBusy(true);
    try {
      const r = await m365Api.verifyStart();
      if (r.url) window.location.assign(r.url); else load();
    } catch (e) { setError(errorText(e, { fallbackKey: "m365.proof.failed" })); } finally { setBusy(false); }
  };
  const download = async (what: "teams-app" | "addin-manifests", file: string) => {
    setError(null);
    try { await m365Api.download(what, file); } catch { setError(t("m365.err.download")); }
  };

  const steps = view ? setupSteps(view) : [];
  return (
    <div className="mx-auto grid max-w-3xl gap-4 p-4 sm:p-6" data-testid="m365">
      <p className="text-[13px] leading-snug text-mute">{t("m365.intro")}</p>

      {view && (
        <section className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid="m365-status">
          <h3 className="text-[13px] font-semibold text-ink">{t("m365.status.title")}</h3>
          {steps.map((s) => (
            <div key={s.id} className="flex items-center gap-2 text-[13px]" data-testid={`m365-step-${s.id}`}>
              <span aria-hidden className={`inline-block h-2.5 w-2.5 rounded-full ${s.state === "ok" ? "bg-green-600" : "bg-amber-500"}`} />
              <span className="text-ink">{t(`m365.status.${s.id}`)}</span>
              <span className="ml-auto text-[12px] text-mute">{t(s.state === "ok" ? "m365.status.ok" : "m365.status.todo")}</span>
            </div>
          ))}
          {steps.some((s) => s.owner && s.state === "todo") && <p className="text-[12px] text-mute">{t("m365.status.ownerPart")}</p>}
        </section>
      )}

      {proofMsg && <div role="status" data-testid="m365-proof-result" className={`rounded-lg border px-3 py-2 text-[12.5px] ${proofMsg === "m365.proof.ok" ? "border-green-600/40 text-green-700" : "border-red-400/60 text-red-600"}`}>{t(proofMsg)}</div>}
      {view && needsProof(view) && (
        <section className="grid gap-2 rounded-lg border border-amber-500/50 px-3 py-3" data-testid="m365-proof">
          <h3 className="text-[13px] font-semibold text-ink">{t("m365.proof.title")}</h3>
          <p className="text-[12.5px] text-mute">{t("m365.proof.help")}</p>
          <div><button type="button" className={btnPrimary} data-testid="m365-prove" disabled={busy || !view.proof_available} onClick={() => void prove()}>{t("m365.proof.button")}</button></div>
          {!view.proof_available && <p className="text-[12px] text-mute">{t("m365.proof.unavailable")}</p>}
        </section>
      )}
      {view?.bound && view.verified && <div className="text-[12px] text-mute" data-testid="m365-verified">{t("m365.proof.done", { by: view.verified_by ?? "" })}</div>}

      <fieldset className="grid gap-3 rounded-lg border border-line px-3 py-3">
        <label className="grid gap-1 text-[12.5px] text-ink2">{t("m365.tenant.label")}
          <input className={`${inputCls} font-mono`} data-testid="m365-tenant" value={tenant} onChange={(e) => setTenant(e.target.value)} placeholder="11111111-2222-3333-4444-555555555555" spellCheck={false} maxLength={36} />
          <span className="text-[11.5px] text-mute">{t("m365.tenant.help")}</span>
        </label>
        <label className="flex items-center gap-2 text-[13px] text-ink"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />{t("m365.enabled")}</label>

        <div className="grid gap-1.5" data-testid="m365-offices">
          <b className="text-[12.5px] text-ink2">{t("m365.offices.title")}</b>
          <label className="flex items-center gap-2 text-[13px]"><input type="radio" name="m365-offices" checked={allOffices} onChange={() => setAllOffices(true)} />{t("m365.offices.all")}</label>
          <label className="flex items-center gap-2 text-[13px]"><input type="radio" name="m365-offices" checked={!allOffices} onChange={() => setAllOffices(false)} />{t("m365.offices.some")}</label>
          {!allOffices && (
            <div className="grid gap-1 pl-6">
              {offices.map((o) => (
                <label key={o.id} className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={picked.includes(o.id)} onChange={() => setPicked(toggleOffice(picked, o.id))} />{o.name}</label>
              ))}
            </div>
          )}
          <span className="text-[11.5px] text-mute">{t("m365.offices.help")}</span>
        </div>

        <label className="grid gap-1 text-[12.5px] text-ink2">{t("m365.locale")}
          <select className={`${inputCls} max-w-[200px]`} value={locale} onChange={(e) => setLocale(e.target.value as M365View["locale"])}>
            <option value="es">Español</option><option value="en">English</option><option value="pt">Português</option>
          </select>
        </label>
        <label className="grid gap-0.5 text-[13px] text-ink">
          <span className="flex items-center gap-2"><input type="checkbox" checked={highRisk} onChange={(e) => setHighRisk(e.target.checked)} />{t("m365.highRisk")}</span>
          <span className="pl-6 text-[11.5px] text-mute">{t("m365.highRisk.help")}</span>
        </label>

        <div className="flex flex-wrap gap-2">
          <button type="button" className={btnPrimary} data-testid="m365-save" disabled={busy || !tenant.trim()} onClick={() => void save()}>{t("m365.save")}</button>
          {view?.bound && <button type="button" className={btnDanger} disabled={busy} onClick={() => void disconnect()}>{t("m365.disconnect")}</button>}
          {saved && <span role="status" className="self-center text-[12.5px] text-green-700">{t("m365.saved")}</span>}
        </div>
      </fieldset>

      <section className="grid gap-2 rounded-lg border border-line px-3 py-3">
        <h3 className="text-[13px] font-semibold text-ink">{t("m365.teams.title")}</h3>
        <p className="text-[12.5px] text-mute">{t("m365.teams.help")}</p>
        <div><button type="button" className={btnGhost} data-testid="m365-dl-teams" disabled={!view || !canDownload(view)} onClick={() => void download("teams-app", "mymlflow-office-teams.zip")}>{t("m365.teams.download")}</button></div>
        {view && <div className="text-[12px] text-mute">{t("m365.teams.endpoint")}: <code className="break-all font-mono">{view.messages_url}</code></div>}
      </section>

      <section className="grid gap-2 rounded-lg border border-line px-3 py-3">
        <h3 className="text-[13px] font-semibold text-ink">{t("m365.addin.title")}</h3>
        <p className="text-[12.5px] text-mute">{t("m365.addin.help")}</p>
        <div><button type="button" className={btnGhost} data-testid="m365-dl-addin" disabled={!view || !canDownload(view)} onClick={() => void download("addin-manifests", "mymlflow-office-addins.zip")}>{t("m365.addin.download")}</button></div>
        {view && !canDownload(view) && <p className="text-[12px] text-mute">{t(view.bound ? "m365.needProof" : "m365.needTenant")}</p>}
      </section>

      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
    </div>
  );
}
