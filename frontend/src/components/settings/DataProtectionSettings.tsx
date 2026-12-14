"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { guardApi, type ByokView, type GuardView } from "@/lib/dataProtectionApi";
import { GUARD_PROVIDERS, regionBlocked, setProviderRegion, toggleIn, zdrBlocked, zdrMode, type GuardSettings } from "@/lib/dataProtectionLogic";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

/**
 * Data protection of the company: zero retention per model provider, where its data may be processed, and its own key.
 * Contract: backend/internal/api/dataguard.go. Only the platform administration (TI) and compliance change it; the server
 * decides, this screen shows. Departments can make zero retention mandatory for themselves (ZeroRetentionControl).
 */
export function DataProtectionSettings() {
  const { t } = useT();
  const [view, setView] = useState<GuardView | null>(null);
  const [draft, setDraft] = useState<GuardSettings | null>(null);
  const [byok, setByok] = useState<ByokView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [kind, setKind] = useState("");
  const [keyRef, setKeyRef] = useState("");
  const [note, setNote] = useState("");
  const [confirmRevoke, setConfirmRevoke] = useState(false);

  const load = useCallback(() => {
    guardApi.get().then((v) => { setView(v); setDraft(v.settings); setError(null); }).catch((e) => setError(errorText(e, { fallbackKey: "dp.err.load" })));
    guardApi.byok().then((b) => { setByok(b); setKind((k) => k || b.kinds[0] || ""); }).catch(() => setByok(null));
  }, []);
  useEffect(load, [load]);

  if (!view || !draft) return <div className="mx-auto max-w-3xl p-4 sm:p-6">{error ? <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div> : null}</div>;

  const act = async (fn: () => Promise<unknown>, ok: string, key = "dp.err.save") => {
    setBusy(true); setError(null); setDone(null);
    try { await fn(); setDone(ok); load(); } catch (e) { setError(errorText(e, { fallbackKey: key })); } finally { setBusy(false); }
  };
  const blockedZ = zdrBlocked(draft);
  const blockedR = regionBlocked(draft);
  const dirty = JSON.stringify(draft) !== JSON.stringify(view.settings);
  const regions = view.regions;
  const regionName = (r: string) => t(`dp.region.${r}`);

  return (
    <div className="mx-auto grid max-w-3xl gap-4 p-4 sm:p-6" data-testid="data-protection">
      <p className="text-[13px] leading-snug text-mute">{t("dp.intro")}</p>

      <fieldset className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid="dp-zdr">
        <legend className="px-1 text-[13px] font-semibold text-ink">{t("dp.zdr.title")} <ConceptHelp id="zeroRetention" className="ml-1.5" /></legend>
        <p className="text-[12.5px] leading-snug text-mute">{t("dp.zdr.intro")}</p>
        <label className="flex items-start gap-2 text-[13px] text-ink">
          <input type="checkbox" data-testid="dp-zdr-required" className="mt-1" checked={draft.zero_retention_required} disabled={busy}
            onChange={(e) => setDraft({ ...draft, zero_retention_required: e.target.checked })} />
          <span><b>{t("dp.zdr.required")}</b><span className="block text-[12px] text-mute">{t("dp.zdr.requiredHelp")}</span></span>
        </label>
        <div className="grid gap-1.5">
          {GUARD_PROVIDERS.map((p) => (
            <div key={p} className="flex flex-wrap items-center gap-2 rounded-lg border border-line px-3 py-2 text-[13px]" data-testid={`dp-prov-${p}`}>
              <span className="min-w-[110px] font-semibold text-ink">{t(`dp.prov.${p}`)}</span>
              {zdrMode(p) === "request" ? (
                <span className="text-[12px] text-mute">{t("dp.zdr.byRequest")}</span>
              ) : (
                <label className="flex items-center gap-2 text-[12.5px] text-ink2">
                  <input type="checkbox" checked={draft.zdr_attested.includes(p)} disabled={busy} onChange={() => setDraft({ ...draft, zdr_attested: toggleIn(draft.zdr_attested, p) })} />
                  {t("dp.zdr.attest")}
                </label>
              )}
              {draft.zero_retention_required && zdrMode(p) === "contract" && !draft.zdr_attested.includes(p) && <span className="ml-auto text-[12px] font-semibold text-amber-700">{t("dp.zdr.blocked")}</span>}
            </div>
          ))}
        </div>
        {draft.zdr_attested.length > 0 && <p className="text-[11.5px] text-mute">{draft.zdr_attested_by ? t("dp.zdr.attestedBy", { when: draft.zdr_attested_at ? fmtDateTime(draft.zdr_attested_at) : "" }) : t("dp.zdr.attestNote")}</p>}
        {blockedZ.length > 0 && <p role="note" className="text-[12.5px] leading-snug text-amber-700">{t("dp.zdr.warn", { providers: blockedZ.map((p) => t(`dp.prov.${p}`)).join(", ") })}</p>}
      </fieldset>

      <fieldset className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid="dp-region">
        <legend className="px-1 text-[13px] font-semibold text-ink">{t("dp.region.title")} <ConceptHelp id="residency" className="ml-1.5" /></legend>
        <p className="text-[12.5px] leading-snug text-mute">{t("dp.region.intro")}</p>
        <label className="grid gap-1 text-[12.5px] text-ink2">{t("dp.region.home")}
          <select className={inputCls} data-testid="dp-home" value={draft.home_region} disabled={busy} onChange={(e) => setDraft({ ...draft, home_region: e.target.value })}>
            <option value="">{t("dp.region.none")}</option>
            {regions.map((r) => <option key={r} value={r}>{regionName(r)}</option>)}
          </select>
        </label>
        <div className="grid gap-1 text-[12.5px] text-ink2">{t("dp.region.allowed")}
          <div className="flex flex-wrap gap-1.5">
            {regions.map((r) => (
              <label key={r} className={`flex items-center gap-1 rounded-md border px-2 py-1 ${draft.allowed_regions.includes(r) ? "border-[#0A66C2] bg-panel2/60" : "border-line"}`}>
                <input type="checkbox" checked={draft.allowed_regions.includes(r)} disabled={busy} onChange={() => setDraft({ ...draft, allowed_regions: toggleIn(draft.allowed_regions, r) })} />{regionName(r)}
              </label>
            ))}
          </div>
        </div>
        <div className="grid gap-1.5">
          <span className="text-[12.5px] text-ink2">{t("dp.region.where")}</span>
          {GUARD_PROVIDERS.map((p) => (
            <label key={p} className="flex flex-wrap items-center gap-2 text-[13px]">
              <span className="min-w-[110px] font-semibold text-ink">{t(`dp.prov.${p}`)}</span>
              <select className="rounded-lg border border-line-strong bg-panel px-2 py-1 text-[12.5px]" aria-label={t("dp.region.where")} value={draft.provider_regions[p] ?? ""} disabled={busy}
                onChange={(e) => setDraft({ ...draft, provider_regions: setProviderRegion(draft.provider_regions, p, e.target.value) })}>
                <option value="">{t("dp.region.unknown")}</option>
                {regions.map((r) => <option key={r} value={r}>{regionName(r)}</option>)}
              </select>
              {blockedR.includes(p) && <span className="text-[12px] font-semibold text-amber-700">{t("dp.region.blocked")}</span>}
            </label>
          ))}
        </div>
        {blockedR.length > 0 && <p role="note" className="text-[12.5px] leading-snug text-amber-700">{t("dp.region.warn")}</p>}
      </fieldset>

      <div><button type="button" data-testid="dp-save" className={btnPrimary} disabled={busy || !dirty} onClick={() => void act(() => guardApi.put(draft), t("dp.saved"))}>{busy ? t("rules.saving") : t("dp.save")}</button></div>

      {byok && (
        <fieldset className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid="dp-byok">
          <legend className="px-1 text-[13px] font-semibold text-ink">{t("dp.key.title")} <ConceptHelp id="byok" className="ml-1.5" /></legend>
          <p className="text-[12.5px] leading-snug text-mute">{t("dp.key.intro")}</p>
          {!byok.config ? (
            byok.kinds.length === 0 ? <p className="text-[12.5px] text-mute">{t("dp.key.unavailable")}</p> : (
              <div className="grid gap-2">
                <select className={inputCls} aria-label={t("dp.key.service")} value={kind} onChange={(e) => setKind(e.target.value)}>{byok.kinds.map((k) => <option key={k} value={k}>{k}</option>)}</select>
                <input className={inputCls} aria-label={t("dp.key.ref")} placeholder={t("dp.key.ref")} value={keyRef} onChange={(e) => setKeyRef(e.target.value)} maxLength={500} />
                <div><button type="button" data-testid="dp-key-enable" className={btnPrimary} disabled={busy || !kind || !keyRef.trim()} onClick={() => void act(() => guardApi.byokEnable(kind, keyRef.trim()), t("dp.key.enabled"), "dp.err.key")}>{t("dp.key.enable")}</button></div>
              </div>
            )
          ) : byok.config.status === "active" ? (
            <div className="grid gap-2">
              <p className="text-[13px] font-semibold text-emerald-700">{t("dp.key.active", { when: fmtDateTime(byok.config.enabled_at) })}</p>
              {confirmRevoke ? (
                <div className="grid gap-2 rounded-lg border border-red-300 p-3">
                  <p className="text-[12.5px] leading-snug text-red-700">{t("dp.key.revokeWarn")}</p>
                  <input className={inputCls} aria-label={t("dp.key.note")} placeholder={t("dp.key.note")} value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} />
                  <div className="flex gap-2">
                    <button type="button" data-testid="dp-key-revoke" className={btnDanger} disabled={busy} onClick={() => void act(async () => { await guardApi.byokRevoke(note); setConfirmRevoke(false); }, t("dp.key.revoked"), "dp.err.key")}>{t("dp.key.revoke")}</button>
                    <button type="button" className={btnGhost} onClick={() => setConfirmRevoke(false)}>{t("dp.cancel")}</button>
                  </div>
                </div>
              ) : <div><button type="button" data-testid="dp-key-revoke-ask" className={btnDanger} onClick={() => setConfirmRevoke(true)}>{t("dp.key.revokeAsk")}</button></div>}
            </div>
          ) : (
            <div className="grid gap-2">
              <p role="alert" className="text-[13px] font-semibold text-red-600">{t("dp.key.isRevoked")}</p>
              <div><button type="button" data-testid="dp-key-restore" className={btnPrimary} disabled={busy} onClick={() => void act(() => guardApi.byokRestore(), t("dp.key.restored"), "dp.err.key")}>{t("dp.key.restore")}</button></div>
            </div>
          )}
        </fieldset>
      )}
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
      {done && <div role="status" className="text-[12.5px] font-semibold text-emerald-700">{done}</div>}
    </div>
  );
}

/** Zero retention for ONE department (and everything under it): mandatory here, or inherited from above. */
export function ZeroRetentionControl({ officeId, canChange }: { officeId: string; canChange: boolean }) {
  const { t } = useT();
  const [v, setV] = useState<{ own: boolean; required: boolean; inherited_from_name?: string; inherited_from?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => { guardApi.office(officeId).then((x) => { setV(x); setError(null); }).catch(() => setV(null)); }, [officeId]);
  useEffect(load, [load]);
  if (!v) return null;
  const inherited = v.required && !v.own;
  const set = async (required: boolean) => {
    setBusy(true); setError(null);
    try { setV(await guardApi.setOffice(officeId, required)); } catch (e) { setError(errorText(e, { fallbackKey: "dp.err.save" })); } finally { setBusy(false); }
  };
  return (
    <fieldset className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid="zdr-office">
      <legend className="px-1 text-[13px] font-semibold text-ink">{t("dp.office.title")}</legend>
      <p className="text-[12.5px] leading-snug text-mute">{t("dp.office.intro")}</p>
      <label className="flex items-start gap-2 text-[13px] text-ink">
        <input type="checkbox" className="mt-1" checked={v.required} disabled={busy || !canChange || inherited} onChange={(e) => void set(e.target.checked)} />
        <span><b>{t("dp.office.required")}</b>
          {inherited && <span className="block text-[12px] text-mute">{v.inherited_from === "org" ? t("dp.office.fromCompany") : t("dp.office.fromAbove", { name: v.inherited_from_name ?? "" })}</span>}
          {!canChange && !inherited && <span className="block text-[12px] text-mute">{t("dp.office.askTi")}</span>}
        </span>
      </label>
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
    </fieldset>
  );
}
