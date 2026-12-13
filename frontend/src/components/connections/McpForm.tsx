"use client";
import { useState, type RefObject } from "react";
import { useT } from "@/lib/i18n";
import { connApi, mcpApi, errCode } from "@/lib/connections/api";
import { defaultScopes, isOAuthMcp, loginAction, loginState, oauthErrorKey, offeredScopes, reasonKey, toggleScope } from "@/lib/connections/mcpOauth";
import {
  actionCount, discoverErrorKey, draftToMcpSource, mergeDiscovered, needsConfirm,
  readOnlyCount, readOnlyDiff, readOnlyNames, setReadOnly, togglePicked, validateMcp,
  type McpDraft, type McpErrCode, type McpErrors,
} from "@/lib/connections/mcpSource";
import { useConnections } from "@/lib/connections/store";
import type { ApiSource, Connection, McpToolDef } from "@/lib/connections/types";
import { Btn } from "../ui";
import { Field, inputCls } from "./shared";
import { connectorErrKey } from "@/lib/connectorsLogic";
import { McpRoute, McpRouteLine } from "./McpRoute";
import { ErpProfileSelect, ErpReportSection } from "./ErpProfile";

/** Forms of the mcp provider ("Servidor MCP"). The key lives in the uncontrolled input given by the wizard (keyRef):
 *  it is read from the DOM when "Discover tools" or "Save" is pressed and is never kept in React state. */

type SetDraft = (fn: (d: McpDraft) => McpDraft) => void;

function FieldErr({ code, testId }: { code?: McpErrCode; testId?: string }) {
  const { t } = useT();
  if (!code) return null;
  return <span data-testid={testId} data-code={code} className="mt-1 block text-[11px] font-medium text-err">{t(`conn.mcp.err.${code}`)}</span>;
}

/** What the admin reads on each tool: its name, whether it runs by itself, and the inputs it takes. The description is
 *  the server's own text: shown here as plain text, never given to an agent. */
function ToolRow({ tool, onToggle }: { tool: McpToolDef; onToggle?: (on: boolean) => void }) {
  const { t } = useT();
  return (
    <li data-testid={`conn-mcp-tool-${tool.name}`} data-read-only={!!tool.read_only} className="rounded-xl border border-line bg-panel2 px-2.5 py-2 text-xs">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {onToggle ? (
          <label className="flex cursor-pointer items-center gap-2">
            <input type="checkbox" data-testid={`conn-mcp-readonly-${tool.name}`} checked={!!tool.read_only} onChange={(e) => onToggle(e.target.checked)} />
            <b className="break-all font-mono text-[12px]">{tool.name}</b>
          </label>
        ) : <b className="break-all font-mono text-[12px]">{tool.name}</b>}
        <span className={`rounded-full px-2 text-[10px] font-semibold ${tool.read_only ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>
          {t(tool.read_only ? "conn.mcp.readOnly" : "conn.mcp.needsApproval")}
        </span>
      </div>
      {tool.changed && <p data-testid={`conn-mcp-changed-${tool.name}`} className="mt-1 font-semibold text-amber-700">{t("conn.mcp.changed")}</p>}
      {tool.new && <p className="mt-1 font-semibold text-amber-700">{t("conn.mcp.newTool")}</p>}
      {tool.description && <p className="mt-1 whitespace-pre-wrap text-mute">{tool.description}</p>}
      {!!tool.params?.length && <p className="mt-0.5 text-[11px] text-mute">{t("conn.mcp.params", { list: tool.params.join(", ") })}</p>}
    </li>
  );
}

/** Which of the server's tools an agent may use: all of them (the default) or only the ticked ones. `picked` null = all.
 *  The server enforces it: a tool outside the pick is refused before anything is asked or sent. */
export function ToolPicker({ tools, picked, onChange, testId }: { tools: McpToolDef[]; picked: string[] | null; onChange: (p: string[] | null) => void; testId: string }) {
  const { t } = useT();
  if (tools.length === 0) return null;
  return (
    <div data-testid={testId} className="space-y-1.5">
      <div className="flex flex-wrap gap-3 text-xs">
        <label className="flex cursor-pointer items-center gap-1.5">
          <input type="radio" data-testid={`${testId}-all`} checked={picked === null} onChange={() => onChange(null)} />{t("conn.mcp.pickAll")}
        </label>
        <label className="flex cursor-pointer items-center gap-1.5">
          <input type="radio" data-testid={`${testId}-some`} checked={picked !== null} onChange={() => onChange(picked ?? tools.map((x) => x.name))} />{t("conn.mcp.pickSome")}
        </label>
      </div>
      {picked !== null && (
        <ul className="space-y-1 pl-1">
          {tools.map((tool) => (
            <li key={tool.name}>
              <label className="flex cursor-pointer items-center gap-2 text-xs">
                <input type="checkbox" data-testid={`${testId}-${tool.name}`} checked={picked.includes(tool.name)} onChange={() => onChange(togglePicked(picked, tools, tool.name))} />
                <span className="break-all font-mono text-[12px]">{tool.name}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
      {picked !== null && picked.length === 0 && <p className="text-[11px] font-medium text-err">{t("conn.mcp.pickNone")}</p>}
    </div>
  );
}

/** A server that asks the company to log in (OAuth): who will log the admin in, which permissions are asked for (the admin
 *  ticks them before anything is authorised) and, when the server cannot register the app by itself, the client of an
 *  app registered for it. The client secret goes in the same uncontrolled input the key uses (keyRef). */
function McpLoginFields({ draft, setDraft, keyRef }: { draft: McpDraft; setDraft: SetDraft; keyRef: RefObject<HTMLInputElement | null> }) {
  const { t } = useT();
  const p = draft.probe;
  if (!p) return null;
  const scopes = offeredScopes(p);
  return (
    <div data-testid="conn-mcp-login" className="space-y-2.5 rounded-xl border border-accent/30 bg-accent/5 p-3 text-xs">
      <p className="font-semibold">{t("mcpoauth.found", { host: p.issuer_host || "—" })}</p>
      <p className="text-mute">{t("mcpoauth.foundHelp")}</p>
      <div>
        <div className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("mcpoauth.scopes")}</div>
        <p className="mb-1 text-[11px] text-mute">{t("mcpoauth.scopesHelp")}</p>
        {scopes.length === 0 ? <p data-testid="conn-mcp-login-noscopes" className="text-mute">{t("mcpoauth.noScopes")}</p> : (
          <ul className="space-y-1">
            {scopes.map((s) => (
              <li key={s}>
                <label className="flex cursor-pointer items-center gap-2">
                  <input type="checkbox" data-testid={`conn-mcp-scope-${s}`} checked={draft.oauth_scopes.includes(s)}
                    onChange={() => setDraft((d) => ({ ...d, oauth_scopes: toggleScope(d.oauth_scopes, s) }))} />
                  <span className="break-all font-mono text-[12px]">{s}</span>
                </label>
              </li>
            ))}
          </ul>
        )}
      </div>
      {!p.can_register && (
        <div className="space-y-2">
          <p data-testid="conn-mcp-login-client-help" className="text-mute">{t("mcpoauth.clientHelp")}</p>
          <Field label={t("mcpoauth.clientId")}>
            <input data-testid="conn-mcp-client-id" className={`${inputCls} font-mono`} autoComplete="off" autoCapitalize="none" spellCheck={false} maxLength={300}
              value={draft.oauth_client_id} onChange={(e) => setDraft((d) => ({ ...d, oauth_client_id: e.target.value }))} />
          </Field>
          <Field label={t("mcpoauth.clientSecret")} hint={t("mcpoauth.clientSecretHint")}>
            <input ref={keyRef} data-testid="conn-mcp-client-secret" data-sensitive type="password" autoComplete="new-password" data-1p-ignore data-lpignore="true" spellCheck={false} className={inputCls} />
          </Field>
        </div>
      )}
      <button type="button" data-testid="conn-mcp-use-key" className="text-[11px] font-medium text-accent hover:underline" onClick={() => setDraft((d) => ({ ...d, login: "key" }))}>{t("mcpoauth.useKey")}</button>
    </div>
  );
}

function StepTitle({ n, k }: { n: number; k: string }) {
  const { t } = useT();
  return <h3 className="flex items-center gap-2 text-xs font-semibold"><span className="grid h-5 w-5 place-items-center rounded-full bg-accent/10 text-[11px] text-accent">{n}</span>{t(k)}</h3>;
}

export function McpFields({ draft, setDraft, errors, keyRef, office }: {
  draft: McpDraft; setDraft: SetDraft; errors: McpErrors | null; keyRef: RefObject<HTMLInputElement | null>; office?: string;
}) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [detecting, setDetecting] = useState(false);
  const [detectMsg, setDetectMsg] = useState<string | null>(null);
  const oauth = !draft.connector_id && draft.login === "oauth" && !!draft.probe;

  /** Asks the server how the company gets in: a login (OAuth) or a key. Nothing is stored. */
  const detect = async () => {
    const e = validateMcp(draft);
    if (e.base_url) { setDetectMsg(t("conn.mcp.fix")); return; }
    setDetecting(true); setDetectMsg(null);
    try {
      const p = await mcpApi.detect(draft.base_url.trim(), office);
      if (p.required) setDraft((d) => ({ ...d, probe: p, login: "oauth", tools: [], oauth_scopes: defaultScopes(p), oauth_client_id: "" }));
      else { setDraft((d) => ({ ...d, probe: p, login: "key" })); setDetectMsg(t("mcpoauth.detect.key")); }
    } catch (x) { setDetectMsg(t(`mcpoauth.err.${oauthErrorKey(errCode(x))}`)); }
    finally { setDetecting(false); }
  };

  const discover = async () => {
    const e = validateMcp(draft);
    if (e.base_url || e.auth_name || e.connector) { setErr(t("conn.mcp.fix")); return; }
    const key = draft.no_key ? "" : (keyRef.current?.value ?? "");
    if (!draft.no_key && !key) { setErr(t("conn.mcp.keyMissing")); return; }
    setBusy(true); setErr(null);
    try {
      const found = await mcpApi.discover(draftToMcpSource({ ...draft, tools: [] }), key, office);
      setDraft((d) => ({ ...d, tools: mergeDiscovered(found, d.tools) }));
    } catch (x) { setErr(t(connectorErrKey(errCode(x)) ?? `conn.mcp.discoverErr.${discoverErrorKey(errCode(x))}`)); }
    finally { setBusy(false); }
  };

  return (
    <div className="space-y-3">
      <StepTitle n={1} k="conn.mcp.step1" />
      <McpRoute draft={draft} setDraft={setDraft} errors={errors} />
      <Field label={t("conn.mcp.url")} hint={t(draft.connector_id ? "mcpnet.route.urlHint" : "conn.mcp.urlHint")}>
        <input data-testid="conn-mcp-url" className={inputCls} type="url" inputMode="url" autoComplete="off" autoCapitalize="none" spellCheck={false}
          placeholder={draft.connector_id ? "http://erp.interno:8080/mcp" : "https://mcp.example.com/mcp"} value={draft.base_url} onChange={(e) => setDraft((d) => ({ ...d, base_url: e.target.value, tools: [], probe: null, login: "key" }))} />
        <FieldErr code={errors?.base_url} testId="conn-mcp-err-url" />
      </Field>
      <ErpProfileSelect value={draft.profile} onChange={(profile) => setDraft((d) => ({ ...d, profile }))} />
      <StepTitle n={2} k="conn.mcp.step2" />
      {draft.connector_id ? (
        <p data-testid="conn-mcp-no-oauth" className="text-[11px] text-mute">{t("mcpnet.route.noOauth")}</p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <Btn data-testid="conn-mcp-detect" disabled={detecting} onClick={detect}>{detecting ? t("mcpoauth.detect.working") : t("mcpoauth.detect.button")}</Btn>
          <span className="text-[11px] text-mute">{t("mcpoauth.detect.help")}</span>
        </div>
      )}
      {detectMsg && <p data-testid="conn-mcp-detect-msg" className="text-[11px] font-medium text-mute">{detectMsg}</p>}
      {oauth && <McpLoginFields draft={draft} setDraft={setDraft} keyRef={keyRef} />}
      {!oauth && (
        <label className="flex items-start gap-2 text-xs">
          <input type="checkbox" className="mt-0.5" data-testid="conn-mcp-nokey" checked={draft.no_key} onChange={(e) => setDraft((d) => ({ ...d, no_key: e.target.checked }))} />
          <span>{t("conn.mcp.noKey")}</span>
        </label>
      )}
      {!oauth && !draft.no_key && (
        <>
          <Field label={t("conn.mcp.key")} hint={t("conn.mcp.keyHint")}>
            <input ref={keyRef} data-testid="conn-secret-input" data-sensitive type="password" autoComplete="new-password" data-1p-ignore data-lpignore="true" spellCheck={false} className={inputCls} />
          </Field>
          <label className="flex items-start gap-2 text-xs">
            <input type="checkbox" className="mt-0.5" data-testid="conn-mcp-auth-header" checked={draft.auth_style === "header"}
              onChange={(e) => setDraft((d) => ({ ...d, auth_style: e.target.checked ? "header" : "bearer" }))} />
            <span>{t("conn.mcp.authHeader")}</span>
          </label>
          {draft.auth_style === "header" && (
            <Field label={t("conn.mcp.headerName")}>
              <input data-testid="conn-mcp-auth-name" className={`${inputCls} font-mono`} autoComplete="off" autoCapitalize="none" spellCheck={false} maxLength={100}
                placeholder="X-API-Key" value={draft.auth_name} onChange={(e) => setDraft((d) => ({ ...d, auth_name: e.target.value }))} />
              <FieldErr code={errors?.auth_name} testId="conn-mcp-err-auth-name" />
            </Field>
          )}
        </>
      )}
      <Field label={t("conn.mcp.description")}>
        <input data-testid="conn-mcp-description" className={inputCls} maxLength={500} placeholder={t("conn.mcp.descriptionPlaceholder")}
          value={draft.description} onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))} />
        <FieldErr code={errors?.description} />
      </Field>

      <StepTitle n={3} k="conn.mcp.step3" />
      {oauth ? <p data-testid="conn-mcp-tools-after-login" className="rounded-xl border border-line bg-panel2 px-2.5 py-2 text-[11px] text-mute">{t("mcpoauth.toolsAfter")}</p> : (
      <div>
        <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
          <span className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.mcp.toolsTitle")}</span>
          <Btn data-testid="conn-mcp-discover" disabled={busy} onClick={discover}>
            {busy ? t("conn.mcp.discovering") : t(draft.tools.length ? "conn.mcp.rediscover" : "conn.mcp.discover")}
          </Btn>
        </div>
        <p className="mb-2 text-[11px] text-mute">{t("conn.mcp.toolsHelp")}</p>
        {err && <p data-testid="conn-mcp-discover-error" className="mb-2 text-[11px] font-medium text-err">{err}</p>}
        <FieldErr code={errors?.tools} testId="conn-mcp-err-tools" />
        {draft.tools.length > 0 && (
          <>
            <p data-testid="conn-mcp-count" className="mb-1.5 text-[11px] text-mute">{t("conn.mcp.count", { reads: readOnlyCount(draft.tools), acts: actionCount(draft.tools) })}</p>
            <ul className="max-h-64 space-y-1.5 overflow-y-auto">
              {draft.tools.map((tool) => (
                <ToolRow key={tool.name} tool={tool} onToggle={(on) => setDraft((d) => ({ ...d, tools: setReadOnly(d.tools, tool.name, on) }))} />
              ))}
            </ul>
          </>
        )}
      </div>
      )}
    </div>
  );
}

/** The company login of an MCP connection (drawer): who logs in, what is asked for, where it stands, and the button that
 *  sends the admin to the authorization server (and back). Tokens never reach the screen. */
export function McpLoginSection({ c, canEdit }: { c: Connection; canEdit: boolean }) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const state = loginState(c);
  const action = loginAction(state);
  if (state === "off") return null;
  const host = c.source?.oauth?.issuer ? new URL(c.source.oauth.issuer).host : "—";
  const scopes = c.source?.oauth?.scopes ?? [];
  const go = async () => {
    setBusy(true); setErr(null);
    try { window.location.href = (await connApi.oauthStart(c.id)).auth_url; }
    catch (x) { setErr(t(`mcpoauth.err.${oauthErrorKey(errCode(x))}`)); setBusy(false); }
  };
  const banner = state === "reauth" ? "amber" : state === "failed" ? "red" : null;
  return (
    <div data-testid="conn-mcp-login-section" data-state={state} className="space-y-2">
      <p className="text-mute">{t("mcpoauth.drawer.who", { host })}</p>
      <div>
        <div className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("mcpoauth.scopes")}</div>
        {scopes.length === 0 ? <p className="text-mute">{t("mcpoauth.drawer.noScopes")}</p> : <p className="break-all font-mono text-[12px]">{scopes.join(" · ")}</p>}
      </div>
      {banner && (
        <p data-testid="conn-mcp-login-banner" className={`rounded-xl border px-2.5 py-2 text-[11px] font-medium ${banner === "amber" ? "border-amber-300 bg-amber-50 text-amber-800" : "border-red-300 bg-red-50 text-red-700"}`}>
          {t(state === "reauth" ? "mcpoauth.drawer.reauth" : "mcpoauth.drawer.failed")} {t(reasonKey(c.status_reason ?? undefined))}
        </p>
      )}
      {state === "not_started" && <p className="text-[11px] text-mute">{t("mcpoauth.drawer.notStarted")}</p>}
      {state === "connected" && <p className="text-[11px] text-mute">{t("mcpoauth.drawer.connected", { account: c.account_label ?? host })}</p>}
      {err && <p data-testid="conn-mcp-login-error" className="text-[11px] font-medium text-err">{err}</p>}
      {canEdit && action && (
        <Btn data-testid="conn-mcp-login-start" kind={state === "connected" ? undefined : "primary"} disabled={busy} onClick={go}>
          {busy ? t("conn.working") : t(action === "connect" ? "mcpoauth.connect" : "mcpoauth.reconnect")}
        </Btn>
      )}
      <p className="text-[11px] text-mute">{t("mcpoauth.drawer.disconnectNote")}</p>
    </div>
  );
}

/** Read view of an MCP connection (drawer): where it points and what each tool may do. */
export function McpSummary({ source, hasKey }: { source?: ApiSource; hasKey: boolean }) {
  const { t } = useT();
  if (!source) return <p className="text-mute">{t("conn.src.none")}</p>;
  const tools = source.tools ?? [];
  return (
    <div data-testid="conn-mcp-summary" className="space-y-2">
      <p className="break-all font-mono text-[12px]">{source.base_url}</p>
      <McpRouteLine connectorId={source.connector_id} />
      <p className="text-mute">{t(source.no_key || !hasKey ? "conn.mcp.summaryNoKey" : "conn.mcp.summaryKey")}</p>
      {source.description && <p className="whitespace-pre-wrap">{source.description}</p>}
      {tools.length === 0 ? <p className="text-mute">{t("conn.mcp.none")}</p> : (
        <>
          <p className="text-[11px] text-mute">{t("conn.mcp.count", { reads: readOnlyCount(tools), acts: actionCount(tools) })}</p>
          <ul className="max-h-64 space-y-1.5 overflow-y-auto">{tools.map((tool) => <ToolRow key={tool.name} tool={tool} />)}</ul>
        </>
      )}
      <p className="text-[11px] text-mute">{t("conn.mcp.agentsSee")}</p>
    </div>
  );
}

/** Drawer of an existing MCP connection: discover the server's tools again (the stored key is used on the server, it never
 *  reaches the browser), edit which ones are read-only and confirm. Tools the server changed stay refused until then. */
export function McpDrawerSection({ c, canEdit }: { c: Connection; canEdit: boolean }) {
  const { t } = useT();
  const saved = c.source?.tools ?? [];
  const [tools, setTools] = useState<McpToolDef[]>(saved);
  const [missing, setMissing] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const dirty = needsConfirm(saved, tools, missing) || readOnlyDiff(saved, tools).length > 0;
  const hasChanged = tools.some((x) => x.changed);

  const rediscover = async () => {
    setBusy(true); setErr(null); setDone(false);
    try {
      const r = await mcpApi.tools(c.id);
      setTools(r.tools); setMissing(r.missing);
    } catch (x) { setErr(t(connectorErrKey(errCode(x)) ?? `conn.mcp.discoverErr.${discoverErrorKey(errCode(x))}`)); }
    finally { setBusy(false); }
  };
  const save = async () => {
    setBusy(true); setErr(null);
    try {
      const next = await mcpApi.save(c.id, readOnlyNames(tools));
      setTools(next.source?.tools ?? []); setMissing([]); setDone(true);
      await useConnections.getState().loadConnections();
    } catch (x) { setErr(t(connectorErrKey(errCode(x)) ?? `conn.mcp.discoverErr.${discoverErrorKey(errCode(x))}`)); }
    finally { setBusy(false); }
  };

  return (
    <div data-testid="conn-mcp-summary" className="space-y-2">
      <p className="break-all font-mono text-[12px]">{c.source?.base_url}</p>
      <McpRouteLine connectorId={c.source?.connector_id} />
      {!isOAuthMcp(c) && <p className="text-mute">{t(c.source?.no_key || !c.credential ? "conn.mcp.summaryNoKey" : "conn.mcp.summaryKey")}</p>}
      {c.source?.description && <p className="whitespace-pre-wrap">{c.source.description}</p>}
      {c.source?.profile && <ErpReportSection connectionId={c.id} profile={c.source.profile} />}
      {hasChanged && <p data-testid="conn-mcp-changed-banner" className="rounded-xl border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] font-medium text-amber-800">{t("conn.mcp.changedBanner")}</p>}
      {missing.length > 0 && <p data-testid="conn-mcp-missing" className="rounded-xl border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] font-medium text-amber-800">{t("conn.mcp.missing", { list: missing.join(", ") })}</p>}
      {tools.length === 0 ? <p data-testid="conn-mcp-no-tools" className="text-mute">{t(isOAuthMcp(c) && c.status === "active" ? "mcpoauth.drawer.pickTools" : "conn.mcp.none")}</p> : (
        <>
          <p className="text-[11px] text-mute">{t("conn.mcp.count", { reads: readOnlyCount(tools), acts: actionCount(tools) })}</p>
          <ul className="max-h-64 space-y-1.5 overflow-y-auto">
            {tools.map((tool) => <ToolRow key={tool.name} tool={tool} onToggle={canEdit ? (on) => setTools((l) => setReadOnly(l, tool.name, on)) : undefined} />)}
          </ul>
        </>
      )}
      {err && <p data-testid="conn-mcp-drawer-error" className="text-[11px] font-medium text-err">{err}</p>}
      {done && <p data-testid="conn-mcp-saved" className="text-[11px] font-medium text-emerald-700">{t("conn.mcp.saved")}</p>}
      {canEdit && (
        <div className="flex flex-wrap gap-2">
          <Btn data-testid="conn-mcp-rediscover" disabled={busy} onClick={rediscover}>{busy ? t("conn.mcp.discovering") : t("conn.mcp.rediscoverTools")}</Btn>
          <Btn data-testid="conn-mcp-save-tools" kind="primary" disabled={busy || !dirty} onClick={save}>{t(hasChanged || missing.length ? "conn.mcp.confirmSave" : "conn.mcp.saveTools")}</Btn>
        </div>
      )}
      <p className="text-[11px] text-mute">{t("conn.mcp.agentsSee")}</p>
    </div>
  );
}
