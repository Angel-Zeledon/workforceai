"use client";
import { useState } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { apiAppsApi, type ApiAppInput } from "@/lib/channelsApi";
import { Btn } from "../ui";
import { Field, inputCls, Notice, Panel, useErrText, useLoad, when } from "../admin/AdminParts";
import { DepartmentChecklist } from "./DepartmentChecklist";

const SCOPE_LABEL: Record<string, string> = {
  "requests:read": "api.scope.requestsRead", "requests:write": "api.scope.requestsWrite", "chat:write": "api.scope.chatWrite",
  "deliverables:read": "api.scope.deliverablesRead", "files:read": "api.scope.filesRead", "files:write": "api.scope.filesWrite",
  "approvals:decide": "api.scope.approvalsDecide", "traces:read": "api.scope.tracesRead", "agents:read": "api.scope.agentsRead", "usage:read": "api.scope.usageRead",
  "mcp:read": "api.scope.mcpRead", "mcp:draft": "api.scope.mcpDraft", "mcp:write": "api.scope.mcpWrite",
};

/**
 * Aplicaciones de la API (backend/internal/publicapi): cada aplicación propia de la empresa tiene su clave (se muestra una
 * sola vez), permisos acotados, límite de departamentos y de velocidad, y actúa como servicio por una persona concreta o
 * como la persona que la autoriza (OAuth). Las claves de prueba solo tocan datos de ejemplo.
 */
export function ApiApps() {
  const { t, locale } = useT();
  const errText = useErrText();
  const { data, err, reload } = useLoad(() => apiAppsApi.list());
  const [form, setForm] = useState<ApiAppInput>({ name: "", kind: "live", scopes: ["chat:write"], office_ids: [], on_behalf: false, redirect_uris: [] });
  const [redirects, setRedirects] = useState("");
  const [rpm, setRpm] = useState("");
  const [key, setKey] = useState<string | null>(null);
  const [bad, setBad] = useState<string | null>(null);
  const guard = async (fn: () => Promise<void>) => { setBad(null); try { await fn(); } catch (e) { setBad(errText(e)); } };
  const toggleScope = (s: string) => setForm((f) => ({ ...f, scopes: f.scopes.includes(s) ? f.scopes.filter((x) => x !== s) : [...f.scopes, s] }));
  const create = () => guard(async () => {
    const r = await apiAppsApi.create({ ...form, name: form.name.trim(), rpm: rpm ? Number(rpm) : undefined,
      redirect_uris: redirects.split(/\s+/).filter(Boolean), on_behalf: form.kind === "live" && form.on_behalf });
    setKey(r.key); setForm({ ...form, name: "" }); setRedirects(""); reload();
  });
  const sandbox = form.kind === "sandbox";
  return (
    <Panel testid="api-apps" title={t("api.apps.title")} body={t("api.apps.body")}>
      {(err || bad) && <Notice kind="err">{err || bad}</Notice>}
      {key && (
        <div data-testid="api-app-key" className="space-y-1.5 rounded-lg border border-warn/40 bg-warn/5 p-3">
          <p className="text-[12.5px] font-medium text-warn">{t("api.apps.keyOnce")}</p>
          <code className="block select-all break-all rounded-md border border-line-strong bg-panel2 px-2.5 py-1.5 text-[12px] text-ink">{key}</code>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("api.apps.name")}><input data-testid="api-app-name" className={inputCls} maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Field label={t("api.apps.kind")}>
          <select className={inputCls} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value as ApiAppInput["kind"] })}>
            <option value="live">{t("api.apps.kind.live")}</option>
            <option value="sandbox">{t("api.apps.kind.sandbox")}</option>
          </select>
        </Field>
      </div>
      <fieldset>
        <legend className="mb-1 text-[11.5px] font-medium text-mute">{t("api.apps.scopes")}</legend>
        <div className="flex flex-wrap gap-x-5 gap-y-1">
          {(data?.scopes ?? Object.keys(SCOPE_LABEL)).map((s) => (
            <label key={s} className="flex items-center gap-1.5 text-[12.5px] text-ink"><input type="checkbox" checked={form.scopes.includes(s)} onChange={() => toggleScope(s)} />{SCOPE_LABEL[s] ? t(SCOPE_LABEL[s]) : s}</label>
          ))}
        </div>
      </fieldset>
      {!sandbox && (
        <>
          <div>
            <p className="mb-1 text-[11.5px] font-medium text-mute">{t("api.apps.depts")}</p>
            <p className="mb-1 text-[11.5px] text-mute">{t("api.apps.depts.help")}</p>
            <DepartmentChecklist testId="api-app-offices" value={form.office_ids} onChange={(v) => setForm({ ...form, office_ids: v })} />
          </div>
          <label className="flex items-start gap-2 text-[12.5px] text-ink">
            <input type="checkbox" data-testid="api-app-onbehalf" checked={form.on_behalf} onChange={(e) => setForm({ ...form, on_behalf: e.target.checked })} />
            <span><b>{t("api.apps.onBehalf")}</b> <span className="text-mute">{t("api.apps.onBehalf.help")}</span></span>
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("api.apps.redirects")} hint={t("api.apps.redirects.help")}>
              <textarea className={inputCls} rows={2} placeholder="https://portal.acme.com/callback" value={redirects} onChange={(e) => setRedirects(e.target.value)} />
            </Field>
            <Field label={t("api.apps.rpm")} hint={t("api.apps.rpm.help", { max: data?.max_rpm ?? 600 })}>
              <input className={inputCls} type="number" min={1} max={data?.max_rpm ?? 600} placeholder={String(data?.default_rpm ?? 120)} value={rpm} onChange={(e) => setRpm(e.target.value)} />
            </Field>
          </div>
        </>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Btn kind="primary" data-testid="api-app-create" disabled={!form.name.trim() || form.scopes.length === 0} onClick={create}>{t("api.apps.create")}</Btn>
        <Link href="/desarrolladores" className="text-[12.5px] text-accent hover:underline">{t("api.apps.docs")}</Link>
      </div>
      {data && data.items.length === 0 && <p className="text-mute">{t("api.apps.none")}</p>}
      <ul className="space-y-3">
        {(data?.items ?? []).map((a) => (
          <li key={a.id} data-testid="api-app-row" className={`rounded-lg border border-line p-3 ${a.revoked_at ? "opacity-60" : ""}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <b className="block truncate text-[13px] text-ink">{a.name} <span className="font-normal text-mute">{a.kind === "sandbox" ? t("api.apps.kind.sandbox") : t("api.apps.kind.live")}</span></b>
                <span className="text-[11.5px] text-mute">
                  {a.key_prefix}…{a.key_last4} · {a.scopes.map((s) => (SCOPE_LABEL[s] ? t(SCOPE_LABEL[s]) : s)).join(", ")}
                  {a.office_ids.length > 0 ? ` · ${t("api.apps.limited", { n: a.office_ids.length })}` : ""}
                  {a.on_behalf ? ` · ${t("api.apps.onBehalf.short")}` : ""}
                </span>
                <span className="block text-[11.5px] text-mute">
                  {t("api.apps.usage", { n: a.calls_30d, rpm: a.rpm })}
                  {a.last_used_at ? ` · ${t("api.apps.lastUsed", { when: when(a.last_used_at, locale) })}` : ""}
                  {a.revoked_at ? ` · ${t("api.apps.revoked")}` : ""}
                </span>
              </div>
              {!a.revoked_at && (
                <Btn kind="danger" onClick={() => { if (window.confirm(t("api.apps.revoke.confirm"))) guard(async () => { await apiAppsApi.revoke(a.id); reload(); }); }}>{t("api.apps.revoke")}</Btn>
              )}
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
