"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { gmailApi, type GmailSettings } from "@/lib/channelsApi";
import { officesApi } from "@/lib/officesApi";
import { Btn, Card } from "../ui";
import { ErrorLine, inputCls } from "../connections/shared";
import { DepartmentChecklist } from "./DepartmentChecklist";

const label = "block text-[11px] font-semibold uppercase tracking-wide text-mute";

/**
 * Complemento de Gmail (backend/internal/gmailaddon): un panel lateral en Gmail para resumir un correo, preparar un borrador
 * (nunca se envía solo), convertir un correo en un pedido de un departamento y adjuntar un entregable. Lo instala la
 * administración de la plataforma (TI): dominio de Google Workspace, ID de cliente y departamentos habilitados.
 */
export function GmailAddonCard() {
  const { t } = useT();
  const [cfg, setCfg] = useState<GmailSettings | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    gmailApi.settings().then((s) => { if (s.available === false) setCfg(null); else setCfg(s); }).catch(() => setCfg(null));
    officesApi.list().then((r) => setNames(Object.fromEntries(r.offices.map((o) => [o.id, o.path || o.name])))).catch(() => undefined);
  }, []);
  if (!cfg) return null;

  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setErr(null); setNote(null);
    try { await fn(); } catch { setErr(t("gmail.err.generic")); }
    setBusy(false);
  };
  const save = (enabled?: boolean) => run(async () => {
    setCfg(await gmailApi.save({ ...(enabled === undefined ? {} : { enabled }), workspace_domain: cfg.workspace_domain, client_id: cfg.client_id, office_ids: cfg.office_ids, locale: cfg.locale, inbound: cfg.inbound }));
    setNote(t("gmail.saved"));
  });
  const disconnect = () => { if (window.confirm(t("gmail.disconnect.confirm"))) run(async () => { await gmailApi.disconnect(); setCfg(await gmailApi.settings()); setNote(t("gmail.disconnected")); }); };
  const setInbound = (id: string, v: string) => setCfg({ ...cfg, inbound: { ...cfg.inbound, [id]: v } });

  return (
    <div data-testid="gmail-card">
      <Card title={t("gmail.title")}>
        <div className="space-y-3 text-xs">
          <p className="text-mute">{t("gmail.help")}</p>
          <p data-testid="gmail-status" className={cfg.configured && cfg.enabled ? "text-ok" : "text-mute"}>
            {cfg.configured ? t(cfg.enabled ? "gmail.status.on" : "gmail.status.off", { domain: cfg.workspace_domain }) : t("gmail.status.none")}
          </p>
          <ol className="list-decimal space-y-1 pl-4 text-mute">
            <li>{t("gmail.step.project")}</li>
            <li>{t("gmail.step.client")}</li>
            <li>{t("gmail.step.deploy", { url: cfg.endpoint_base })}</li>
            <li>{t("gmail.step.consent")}</li>
          </ol>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className={label}>{t("gmail.domain")}
              <input data-testid="gmail-domain" className={`${inputCls} mt-1 font-normal normal-case`} placeholder="acme.com" value={cfg.workspace_domain} disabled={busy}
                onChange={(e) => setCfg({ ...cfg, workspace_domain: e.target.value })} />
            </label>
            <label className={label}>{t("gmail.clientId")}
              <input data-testid="gmail-client" className={`${inputCls} mt-1 font-mono font-normal normal-case`} placeholder="123456-abc.apps.googleusercontent.com" value={cfg.client_id} disabled={busy}
                onChange={(e) => setCfg({ ...cfg, client_id: e.target.value })} />
            </label>
          </div>
          <div className="space-y-1">
            <p className={label}>{t("gmail.departments")}</p>
            <p className="text-mute">{t("gmail.departments.help")}</p>
            <DepartmentChecklist testId="gmail-offices" value={cfg.office_ids} disabled={busy} onChange={(v) => setCfg({ ...cfg, office_ids: v })} />
          </div>
          {cfg.office_ids.length > 0 && (
            <div className="space-y-1">
              <p className={label}>{t("gmail.inbound")}</p>
              <p className="text-mute">{t("gmail.inbound.help")}</p>
              {cfg.office_ids.map((id) => (
                <label key={id} className="flex items-center gap-2">
                  <span className="w-48 truncate">{names[id] ?? id}</span>
                  <input className={`${inputCls} font-normal normal-case`} placeholder="finanzas@in.acme.com" value={cfg.inbound[id] ?? ""} disabled={busy} onChange={(e) => setInbound(id, e.target.value)} />
                </label>
              ))}
            </div>
          )}
          <p className="text-mute">{t("gmail.neverSends")}</p>
          <div className="flex flex-wrap items-center gap-2">
            <Btn kind="primary" disabled={busy} data-testid="gmail-save" onClick={() => save()}>{t("gmail.save")}</Btn>
            {cfg.configured && (
              <Btn kind={cfg.enabled ? "danger" : "ok"} disabled={busy} data-testid="gmail-enabled" onClick={() => save(!cfg.enabled)}>{cfg.enabled ? t("gmail.turnOff") : t("gmail.turnOn")}</Btn>
            )}
            {cfg.configured && <Btn kind="danger" disabled={busy} onClick={disconnect}>{t("gmail.disconnect")}</Btn>}
            {note && <span data-testid="gmail-note" className="text-ok">{note}</span>}
          </div>
          <ErrorLine msg={err} />
        </div>
      </Card>
    </div>
  );
}
