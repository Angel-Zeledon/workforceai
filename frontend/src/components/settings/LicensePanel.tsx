"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { licenseApi, type LicenseView, type OfflineReport } from "@/lib/licenseApi";
import { errorText } from "@/lib/errors";
import { ErrorLine } from "../connections/shared";

/** Administración › Licencia: what the company bought, what it covers, when it ends, and the «modo sin conexión» check. */
export function LicensePanel() {
  const { t, locale } = useT();
  const [v, setV] = useState<LicenseView | null>(null);
  const [off, setOff] = useState<OfflineReport | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [ok, setOk] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    licenseApi.view().then((d) => { setV(d); setErr(""); }).catch((e) => setErr(errorText(e)));
    licenseApi.offline().then(setOff).catch(() => setOff(null));
  }, [t]);
  useEffect(() => { load(); }, [load]);

  const day = (iso?: string) => (iso ? new Date(iso).toLocaleDateString(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-CR", { dateStyle: "long", timeZone: "UTC" }) : "—");
  async function onPick(f?: File) {
    if (!f) return;
    setBusy(true); setOk(false); setErr("");
    try { setV(await licenseApi.upload(f)); setOk(true); load(); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); if (file.current) file.current.value = ""; }
  }

  if (!v && !err) return <div className="h-40 animate-pulse rounded-xl bg-panel2" />;
  const s = v?.status;
  const hosted = v?.mode === "hosted";
  return (
    <div data-testid="license-panel" className="mx-auto max-w-3xl space-y-5 p-4 sm:p-6">
      <ErrorLine msg={err} />
      {ok && <div role="status" data-testid="license-ok" className="rounded-md border border-ok/30 bg-ok/5 px-3 py-1.5 text-xs font-medium text-ok">{t("license.uploaded")}</div>}
      {v && s && hosted && <p className="rounded-xl border border-line bg-panel p-5 text-[13px] text-ink2">{t("license.hosted")}</p>}
      {v && s && !hosted && (
        <>
          <section className="rounded-xl border border-line bg-panel p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-[15px] font-semibold text-ink">{s.customer || t("license.none")}</h2>
                <p className="mt-0.5 text-[12.5px] text-mute">{s.edition ? t("license.edition", { name: s.edition }) : ""}</p>
              </div>
              <span data-testid="license-state" data-state={s.state} className={`rounded-full px-3 py-1 text-[12px] font-semibold ${s.state === "valid" ? "bg-ok/10 text-ok" : s.state === "expiring" || s.state === "grace" ? "bg-warn/10 text-warn" : "bg-err/10 text-err"}`}>{t(`license.state.${s.state}`)}</span>
            </div>
            {s.read_only && <p role="alert" className="mt-3 rounded-md bg-err/5 px-3 py-2 text-[12.5px] text-err">{t("license.readOnly")}</p>}
            {s.clock_rollback && <p role="alert" className="mt-3 rounded-md bg-warn/10 px-3 py-2 text-[12.5px] text-warn">{t("license.clock")}</p>}
            {s.maintenance_expired && <p className="mt-3 rounded-md bg-warn/10 px-3 py-2 text-[12.5px] text-warn">{t("license.maintenanceExpired")}</p>}
            <dl className="mt-4 grid gap-x-6 gap-y-2 text-[13px] sm:grid-cols-2">
              <div><dt className="text-mute">{t("license.validUntil")}</dt><dd className="font-medium text-ink">{s.perpetual ? t("license.perpetual") : day(s.valid_until)}</dd></div>
              {s.perpetual ? <div><dt className="text-mute">{t("license.maintenanceUntil")}</dt><dd className="font-medium text-ink">{day(s.maintenance_until)}</dd></div>
                : <div><dt className="text-mute">{t("license.graceUntil")}</dt><dd className="font-medium text-ink">{day(s.grace_until)}</dd></div>}
              <div><dt className="text-mute">{t("license.seats")}</dt><dd className="font-medium text-ink">{v.usage.seats >= 0 ? `${v.usage.seats} / ` : ""}{s.seats || t("license.unlimited")}</dd></div>
              <div><dt className="text-mute">{t("license.departments")}</dt><dd className="font-medium text-ink">{v.usage.departments >= 0 ? `${v.usage.departments} / ` : ""}{s.departments || t("license.unlimited")}</dd></div>
            </dl>
          </section>
          <section className="rounded-xl border border-line bg-panel p-5">
            <h3 className="text-[13px] font-semibold text-ink">{t("license.modules")}</h3>
            <ul className="mt-2 grid gap-1.5 sm:grid-cols-2">
              {v.modules.map((m) => (
                <li key={m.id} data-testid={`license-module-${m.id}`} className="flex items-center justify-between rounded-md bg-panel2 px-3 py-1.5 text-[12.5px]">
                  <span>{t(`license.module.${m.id}`)}</span><span className={m.covered ? "font-semibold text-ok" : "text-mute"}>{m.covered ? t("license.covered") : t("license.notCovered")}</span>
                </li>
              ))}
            </ul>
          </section>
          <section className="rounded-xl border border-line bg-panel p-5">
            <h3 className="text-[13px] font-semibold text-ink">{t("license.upload.title")}</h3>
            <p className="mt-1 text-[12.5px] text-mute">{t("license.upload.body")}</p>
            <input ref={file} type="file" accept=".wflic,.json,application/json,application/octet-stream" className="hidden" data-testid="license-file" onChange={(e) => onPick(e.target.files?.[0])} />
            <button type="button" disabled={busy} data-testid="license-upload" onClick={() => file.current?.click()} className="mt-3 rounded-[10px] bg-accent px-4 py-2 text-[13px] font-semibold text-white disabled:opacity-50">{busy ? t("license.uploading") : t("license.upload.cta")}</button>
          </section>
        </>
      )}
      {off && (
        <section data-testid="offline-check" className="rounded-xl border border-line bg-panel p-5">
          <div className="flex items-center justify-between gap-3">
            <h3 className="text-[13px] font-semibold text-ink">{t("offline.title")}</h3>
            <span data-testid="offline-state" className={`rounded-full px-3 py-1 text-[12px] font-semibold ${off.clean ? "bg-ok/10 text-ok" : "bg-warn/10 text-warn"}`}>
              {off.offline_mode ? (off.clean ? t("offline.clean") : t("offline.leaks")) : t("offline.off")}
            </span>
          </div>
          <p className="mt-1 text-[12.5px] text-mute">{off.offline_mode ? t("offline.on.body") : t("offline.off.body")}</p>
          {off.external.length > 0 && (
            <ul className="mt-3 space-y-1.5">
              {off.external.map((e) => (
                <li key={e.setting + e.host} className="rounded-md bg-warn/10 px-3 py-1.5 text-[12.5px] text-ink2"><span className="font-semibold">{t(`offline.component.${e.component}`)}</span> · {e.host}</li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}
