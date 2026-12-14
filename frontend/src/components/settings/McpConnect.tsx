"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { apiAppsApi } from "@/lib/channelsApi";
import { mcpApi } from "@/lib/mcpApi";
import { officesApi } from "@/lib/officesApi";
import { countOn, endpointLooksUsable, groupTools, levelOf, scopesForLevel, snippets, type McpRisk, type McpTool } from "@/lib/mcpLogic";
import { Btn } from "../ui";
import { ConceptHelp } from "../concepts/ConceptHelp";
import { Field, inputCls, Notice, Panel, useErrText, useLoad, when } from "../admin/AdminParts";

const RISK_CLS: Record<McpRisk, string> = {
  READ: "border-line text-mute", DRAFT: "border-accent/40 text-accent", WRITE: "border-warn/40 text-warn", DESTRUCTIVE: "border-err/40 text-err",
};

function CopyBox({ value, testid, multiline }: { value: string; testid: string; multiline?: boolean }) {
  const { t } = useT();
  const [done, setDone] = useState(false);
  return (
    <div className="flex items-start gap-2">
      {multiline
        ? <pre data-testid={testid} className="min-w-0 flex-1 select-all overflow-x-auto rounded-md border border-line-strong bg-panel2 px-2.5 py-1.5 text-[12px] text-ink">{value}</pre>
        : <code data-testid={testid} className="min-w-0 flex-1 select-all break-all rounded-md border border-line-strong bg-panel2 px-2.5 py-1.5 text-[12px] text-ink">{value}</code>}
      <Btn onClick={async () => { try { await navigator.clipboard.writeText(value); setDone(true); } catch { /* selectable */ } }}>{done ? t("mcp.copied") : t("mcp.copy")}</Btn>
    </div>
  );
}

/**
 * «Conectar por MCP» (backend/internal/mcpserver): la dirección del servidor, cómo agregarlo a Claude Desktop, ChatGPT o Cursor,
 * qué herramientas habilita la empresa y cada departamento (gana la regla más estricta; las destructivas empiezan apagadas) y
 * las conexiones (aplicaciones) que lo usan. Todo actúa como la persona que autoriza: nunca con más permisos que ella.
 */
export function McpConnect() {
  const { t, locale } = useT();
  const errText = useErrText();
  const { data, err, reload } = useLoad(() => mcpApi.settings());
  const [offices, setOffices] = useState<{ id: string; name: string; path?: string }[]>([]);
  const [bad, setBad] = useState<string | null>(null);
  const [key, setKey] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", level: "read" as "read" | "draft" | "write", oauth: true, redirect: "" });
  const [pick, setPick] = useState({ tool: "", office: "" });
  useEffect(() => {
    let live = true;
    officesApi.list().then((r) => { if (live) setOffices(r.offices.map((o) => ({ id: o.id, name: o.name, path: o.path }))); }).catch(() => { /* the card still works without names */ });
    return () => { live = false; };
  }, []);
  const guard = async (fn: () => Promise<void>) => { setBad(null); try { await fn(); } catch (e) { setBad(errText(e)); } };
  const officeName = (id: string) => { const o = offices.find((x) => x.id === id); return o ? (o.path || o.name) : id; };
  const tools = data?.tools ?? [];
  const on = countOn(tools);
  const snip = data ? snippets(data.endpoint, locale) : null;
  const switchTool = (tl: McpTool, enabled: boolean) => guard(async () => { await mcpApi.setCompany(tl.name, enabled); reload(); });
  const offTools = tools.filter((x) => x.offices_off.length > 0);
  const createApp = () => guard(async () => {
    const r = await apiAppsApi.create({ name: form.name.trim(), kind: "live", scopes: scopesForLevel(form.level), office_ids: [], on_behalf: !form.oauth,
      redirect_uris: form.oauth ? form.redirect.split(/\s+/).filter(Boolean) : [] });
    setKey(r.key); setForm({ ...form, name: "", redirect: "" }); reload();
  });
  return (
    <Panel testid="mcp-connect" title={t("mcp.title")} body={t("mcp.body")} help="mcpServer">
      {(err || bad) && <Notice kind="err">{err || bad}</Notice>}
      {!data && !err && <p className="text-mute">{t("mcp.loading")}</p>}
      {data && (
        <>
          <Field label={t("mcp.endpoint")} hint={endpointLooksUsable(data.endpoint) ? undefined : t("mcp.endpoint.https")}>
            <CopyBox value={data.endpoint} testid="mcp-endpoint" />
          </Field>
          <div className="space-y-2">
            <h3 className="text-[13px] font-semibold text-ink">{t("mcp.how.title")}</h3>
            <p className="text-[12px] text-mute">{t("mcp.how.rules")}</p>
            <div className="grid gap-3 lg:grid-cols-2">
              <div className="space-y-1.5 rounded-lg border border-line p-3"><b className="text-[12.5px]">Claude Desktop</b><p className="text-[12px] text-mute">{t("mcp.how.claude")}</p>{snip && <CopyBox multiline value={snip.claudeDesktop} testid="mcp-snippet-claude" />}</div>
              <div className="space-y-1.5 rounded-lg border border-line p-3"><b className="text-[12.5px]">ChatGPT</b><p className="text-[12px] text-mute">{t("mcp.how.chatgpt")}</p></div>
              <div className="space-y-1.5 rounded-lg border border-line p-3"><b className="text-[12.5px]">Cursor</b><p className="text-[12px] text-mute">{t("mcp.how.cursor")}</p>{snip && <CopyBox multiline value={snip.cursor} testid="mcp-snippet-cursor" />}</div>
              <div className="space-y-1.5 rounded-lg border border-line p-3"><b className="text-[12.5px]">{t("mcp.how.ownTitle")}</b><p className="text-[12px] text-mute">{t("mcp.how.own")}</p>{snip && <CopyBox multiline value={snip.own} testid="mcp-snippet-own" />}</div>
            </div>
            <p className="text-[11.5px] text-mute">{t("mcp.how.oauth", { url: data.authorize_url })}</p>
          </div>

          <div className="space-y-2">
            <h3 className="text-[13px] font-semibold text-ink">{t("mcp.tools.title")}<ConceptHelp id="mcpRisk" className="ml-1.5" /></h3>
            <p className="text-[12px] text-mute">{t("mcp.tools.body", { read: on.READ, draft: on.DRAFT, write: on.WRITE, destructive: on.DESTRUCTIVE })}</p>
            <div className="space-y-3">
              {groupTools(tools).map((g) => (
                <div key={g.domain} className="rounded-lg border border-line">
                  <p className="border-b border-line bg-panel2 px-3 py-1.5 text-[12px] font-medium text-ink">{t(`mcp.domain.${g.domain}`)}</p>
                  <ul>
                    {g.tools.map((tl) => (
                      <li key={tl.name} data-testid="mcp-tool-row" className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-3 py-2 first:border-t-0">
                        <div className="min-w-0 flex-1">
                          <b className="text-[12.5px] text-ink">{tl.title}</b>{" "}
                          <span className={`rounded-full border px-1.5 py-0.5 text-[10.5px] ${RISK_CLS[tl.risk]}`}>{t(`mcp.risk.${tl.risk}`)}</span>
                          <p className="text-[11.5px] text-mute">{tl.description}</p>
                          {tl.risk === "DESTRUCTIVE" && <p className="text-[11.5px] text-err">{t("mcp.tool.destructiveWarn")}</p>}
                          {tl.offices_off.length > 0 && <p className="text-[11.5px] text-warn">{t("mcp.tool.offIn", { depts: tl.offices_off.map(officeName).join(", ") })}</p>}
                        </div>
                        <label className="flex items-center gap-1.5 text-[12px] text-ink">
                          <input type="checkbox" data-testid={`mcp-tool-${tl.name}`} checked={tl.company_on} onChange={(e) => switchTool(tl, e.target.checked)} />
                          {tl.company_on ? t("mcp.tool.on") : t("mcp.tool.off")}
                        </label>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>

          <div className="space-y-2">
            <h3 className="text-[13px] font-semibold text-ink">{t("mcp.dept.title")}<ConceptHelp id="mcpSwitches" className="ml-1.5" /></h3>
            <p className="text-[12px] text-mute">{t("mcp.dept.body")}</p>
            <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
              <Field label={t("mcp.dept.pickTool")}>
                <select className={inputCls} value={pick.tool} onChange={(e) => setPick({ ...pick, tool: e.target.value })}>
                  <option value="">{t("mcp.dept.choose")}</option>
                  {tools.filter((x) => x.company_on).map((x) => <option key={x.name} value={x.name}>{x.title}</option>)}
                </select>
              </Field>
              <Field label={t("mcp.dept.pickDept")}>
                <select className={inputCls} value={pick.office} onChange={(e) => setPick({ ...pick, office: e.target.value })}>
                  <option value="">{t("mcp.dept.choose")}</option>
                  {offices.map((o) => <option key={o.id} value={o.id}>{o.path || o.name}</option>)}
                </select>
              </Field>
              <Btn disabled={!pick.tool || !pick.office} onClick={() => guard(async () => { await mcpApi.setOffice(pick.office, pick.tool, false); setPick({ tool: "", office: "" }); reload(); })}>{t("mcp.dept.turnOff")}</Btn>
            </div>
            {offTools.length === 0 && <p className="text-[12px] text-mute">{t("mcp.dept.none")}</p>}
            <ul className="space-y-1">
              {offTools.flatMap((tl) => tl.offices_off.map((o) => (
                <li key={`${tl.name}-${o}`} className="flex items-center justify-between gap-2 text-[12.5px]">
                  <span>{t("mcp.dept.row", { tool: tl.title, dept: officeName(o) })}</span>
                  <Btn onClick={() => guard(async () => { await mcpApi.setOffice(o, tl.name, true); reload(); })}>{t("mcp.dept.remove")}</Btn>
                </li>
              )))}
            </ul>
          </div>

          <div className="space-y-2">
            <h3 className="text-[13px] font-semibold text-ink">{t("mcp.apps.title")}</h3>
            <p className="text-[12px] text-mute">{t("mcp.apps.body")}</p>
            {key && (
              <div data-testid="mcp-app-key" className="space-y-1.5 rounded-lg border border-warn/40 bg-warn/5 p-3">
                <p className="text-[12.5px] font-medium text-warn">{t("mcp.apps.keyOnce")}</p>
                <CopyBox value={key} testid="mcp-app-key-value" />
              </div>
            )}
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={t("mcp.apps.name")}><input data-testid="mcp-app-name" className={inputCls} maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
              <Field label={t("mcp.apps.level")}>
                <select className={inputCls} value={form.level} onChange={(e) => setForm({ ...form, level: e.target.value as "read" | "draft" | "write" })}>
                  <option value="read">{t("mcp.apps.level.read")}</option>
                  <option value="draft">{t("mcp.apps.level.draft")}</option>
                  <option value="write">{t("mcp.apps.level.write")}</option>
                </select>
              </Field>
            </div>
            <label className="flex items-start gap-2 text-[12.5px] text-ink">
              <input type="checkbox" checked={form.oauth} onChange={(e) => setForm({ ...form, oauth: e.target.checked })} />
              <span><b>{t("mcp.apps.mode.oauth")}</b> <span className="text-mute">{t("mcp.apps.mode.oauth.help")}</span></span>
            </label>
            {form.oauth && (
              <Field label={t("mcp.apps.redirect")} hint={t("mcp.apps.redirect.help")}>
                <textarea className={inputCls} rows={2} placeholder="https://claude.ai/api/mcp/auth_callback" value={form.redirect} onChange={(e) => setForm({ ...form, redirect: e.target.value })} />
              </Field>
            )}
            <div><Btn kind="primary" data-testid="mcp-app-create" disabled={!form.name.trim() || (form.oauth && !form.redirect.trim())} onClick={createApp}>{t("mcp.apps.create")}</Btn></div>
            {data.apps.length === 0 && <p className="text-[12px] text-mute">{t("mcp.apps.none")}</p>}
            <ul className="space-y-2">
              {data.apps.map((a) => (
                <li key={a.id} data-testid="mcp-app-row" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-3">
                  <div className="min-w-0">
                    <b className="block truncate text-[13px] text-ink">{a.name}</b>
                    <span className="text-[11.5px] text-mute">
                      {t(`mcp.apps.level.${levelOf(a.scopes) ?? "read"}`)} · {a.on_behalf ? t("mcp.apps.mode.service") : t("mcp.apps.mode.oauth")}
                      {" · "}{a.last_used_at ? t("mcp.apps.lastUsed", { when: when(a.last_used_at, locale) }) : t("mcp.apps.never")} · {t("mcp.apps.calls", { n: a.calls_30d ?? 0 })}
                    </span>
                  </div>
                  <Btn onClick={() => guard(async () => { await apiAppsApi.revoke(a.id); reload(); })}>{t("mcp.apps.revoke")}</Btn>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
    </Panel>
  );
}

