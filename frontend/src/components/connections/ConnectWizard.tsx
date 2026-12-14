"use client";
import { useRef, useState } from "react";
import { MOCK } from "@/lib/config";
import { useT } from "@/lib/i18n";
import { connApi, dbApi, errCode, type CreateConnectionInput, type TestResult } from "@/lib/connections/api";
import { oauthDraftError, oauthErrorKey } from "@/lib/connections/mcpOauth";
import { DATABASE, draftToDatabase, emptyDbDraft, hasDbErrors, looksLikeConnString, validateDb, type DbDraft } from "@/lib/connections/dbSource";
import { buildWarehouseSecret, emptyWhDraft, hasWhErrors, isWarehouse, validateWh, type WhCredErrCode, type WhDraft } from "@/lib/connections/whSource";
import { CUSTOM_API, draftToSource, emptySourceDraft, hasErrors, validateSource, type SourceDraft } from "@/lib/connections/apiSource";
import { draftToMcpSource, emptyMcpDraft, hasMcpErrors, MCP, mcpCapabilities, scopeTools, toolsForCaps, validateMcp, type McpDraft } from "@/lib/connections/mcpSource";
import { useConnections } from "@/lib/connections/store";
import type { CapabilityDef, Connection, ProviderDef } from "@/lib/connections/types";
import { useStore } from "@/lib/store";
import { Btn } from "../ui";
import { AuthStyleFields, SourceFields } from "./ApiSourceForm";
import { DbFields, DbReadOnlyNote, dbErrText, dbTestText } from "./DatabaseForm";
import { McpFields, ToolPicker } from "./McpForm";
import { takeWhCreds, useWhCredRefs, WhCredentialFields, WhFields, WhReadOnlyNote, whErrText, whTestText } from "./WarehouseForm";
import { ErrorLine, errText, Field, inputCls, Modal, useViewer } from "./shared";
import { OfficeField } from "./OfficeField";
import { useConnOffices } from "./useConnOffices";
import { agentFitsConn, officeChoices } from "@/lib/connections/officeLogic";

const STEPS = 5;

/**
 * Connect wizard (spec 11.2). Secrets: the inputs are UNCONTROLLED and are read from the DOM only at submit time,
 * cleared right away, and never stored in React state, Zustand, localStorage or logs.
 */
export function ConnectWizard({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const providers = useConnections((s) => s.providers);
  const agentOrder = useStore((s) => s.agentOrder);
  const agents = useStore((s) => s.agents);
  const [step, setStep] = useState(1);
  const [prov, setProv] = useState<ProviderDef | null>(null);
  const [profile, setProfile] = useState<"read" | "write">("read");
  const [caps, setCaps] = useState<string[]>([]);
  const [label, setLabel] = useState("");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [denyScope, setDenyScope] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [conn, setConn] = useState<Connection | null>(null);
  const [test, setTest] = useState<TestResult | null>(null);
  const [assign, setAssign] = useState<string[]>([]);
  // MCP: the tools each assigned agent may use (null = all of them)
  const [assignTools, setAssignTools] = useState<Record<string, string[] | null>>({});
  // custom_api ("Other platform (API)"): the read-only HTTP source. Never holds the API key.
  const [src, setSrc] = useState<SourceDraft>(emptySourceDraft);
  const [srcShowErrors, setSrcShowErrors] = useState(false);
  const [simulated, setSimulated] = useState(false);
  // database ("Database (read only)"): where it is and what agents may see. Never the password nor the connection string.
  const [db, setDb] = useState<DbDraft>(emptyDbDraft);
  const [dbShowErrors, setDbShowErrors] = useState(false);
  // snowflake / bigquery / databricks (read only): guided fields. Never the token, the key nor the service account file.
  const [wh, setWh] = useState<WhDraft>(() => emptyWhDraft("snowflake"));
  const [whShowErrors, setWhShowErrors] = useState(false);
  const [whCredErr, setWhCredErr] = useState<WhCredErrCode | null>(null);
  const whRefs = useWhCredRefs();
  // mcp ("MCP server"): URL, how the key travels and the tools the admin marks. Never holds the key.
  const [mcp, setMcp] = useState<McpDraft>(emptyMcpDraft);
  const [mcpShowErrors, setMcpShowErrors] = useState(false);
  const [mcpRead, setMcpRead] = useState(true);
  const [mcpAct, setMcpAct] = useState(false);
  const idRef = useRef<HTMLInputElement>(null);
  const secretRef = useRef<HTMLInputElement>(null);
  // D3: the department the connection belongs to ("" = the whole company; a responsible starts on their department)
  const { isAdmin } = useViewer();
  const { offices, agentOffice } = useConnOffices();
  const [officePick, setOffice] = useState<string | null>(null);
  const office = officePick ?? officeChoices(offices, isAdmin)[0]?.id ?? "";
  const officeField = <OfficeField value={office} isAdmin={isAdmin} onChange={setOffice} />;
  const assignable = agentOrder.filter((a) => agentFitsConn(office, agentOffice[a]));
  const isCustom = prov?.id === CUSTOM_API;
  const isDb = prov?.id === DATABASE;
  /** generic read-only sources skip the resource-filter step: 1 -> 2 -> 4 -> 5 */
  const isMcp = prov?.id === MCP;
  const isWh = isWarehouse(prov?.id);
  const isGeneric = isCustom || isDb || isMcp || isWh;
  const liveAvailable = prov?.live_available !== false;
  // errors appear after the first attempt and then follow the typing (they vanish once fixed)
  const srcErrors = srcShowErrors ? validateSource(src) : null;
  const dbErrors = dbShowErrors ? validateDb(db) : null;
  const whErrors = whShowErrors ? validateWh(wh) : null;
  const mcpErrors = mcpShowErrors ? validateMcp(mcp, { needTools: true }) : null;

  const visibleCaps = (p: ProviderDef): CapabilityDef[] => p.capabilities.filter((c) => !p.split_read_write || c.profile === profile);
  const chooseProvider = (p: ProviderDef) => {
    setProv(p); setErr(null);
    const prof = "read" as const; setProfile(prof);
    const custom = p.id === CUSTOM_API || p.id === DATABASE || p.id === MCP || isWarehouse(p.id);
    // custom_api is read-only by design: every read capability, nothing to pick (an MCP server picks its own below)
    setCaps(custom ? p.capabilities.filter((c) => !c.side_effects).map((c) => c.id)
      : p.capabilities.filter((c) => c.default && (!p.split_read_write || c.profile === prof)).map((c) => c.id));
    setFilters(Object.fromEntries(p.resource_filters.filter((f) => f.default !== undefined).map((f) => [f.key, String(f.default)])));
    setLabel(custom && !isWarehouse(p.id) ? "" : t(`conn.provider.${p.id}`));
    setSrc(emptySourceDraft()); setSrcShowErrors(false); setSimulated(p.live_available === false);
    setDb(emptyDbDraft()); setDbShowErrors(false);
    if (isWarehouse(p.id)) setWh(emptyWhDraft(p.id));
    setWhShowErrors(false); setWhCredErr(null);
    setMcp(emptyMcpDraft()); setMcpShowErrors(false); setMcpRead(true); setMcpAct(false);
    setStep(2);
  };
  // custom_api skips the resource-filter step (it has none): 1 -> 2 -> 4 -> 5
  const next = () => {
    if (isDb && step === 2) {
      if (hasDbErrors(validateDb(db))) { setDbShowErrors(true); setErr(t("conn.db.fixErrors")); return; }
      if (db.mode === "url") setSimulated(false); // a pasted connection string is always a live database
      setErr(null); setStep(4); return;
    }
    if (isWh && step === 2) {
      if (hasWhErrors(validateWh(wh))) { setWhShowErrors(true); setErr(t("conn.wh.fixErrors")); return; }
      setErr(null); setStep(4); return;
    }
    if (isCustom && step === 2) {
      if (hasErrors(validateSource(src), { ignoreAuth: true })) { setSrcShowErrors(true); setErr(t("conn.src.fixErrors")); return; }
      setErr(null); setStep(4); return;
    }
    setStep(step + 1);
  };
  const back = () => setStep(isGeneric && step === 4 ? 2 : step - 1);
  const chooseProfile = (p: "read" | "write") => {
    if (!prov) return;
    setProfile(p);
    // Write profile: Gmail starts with drafts only (sending is opt-in); other providers with their write capabilities.
    const writes = prov.capabilities.filter((c) => c.profile === "write");
    const safest = writes.filter((c) => c.id === "mail.draft");
    setCaps(p === "read" ? prov.capabilities.filter((c) => c.profile === "read").map((c) => c.id) : (safest.length ? safest : writes).map((c) => c.id));
  };
  const toggleCap = (id: string) => setCaps((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  const hasWrite = !!prov && caps.some((id) => prov.capabilities.find((c) => c.id === id)?.side_effects);
  const wantsOAuth = !!prov && prov.auth.includes("oauth2_byo_app");

  const resourceScope = () => {
    const out: Record<string, string[] | number> = {};
    for (const f of prov?.resource_filters ?? []) {
      const v = (filters[f.key] ?? "").trim(); if (!v) continue;
      out[f.key] = f.type === "number" ? Number(v) || 0 : v.split(",").map((x) => x.trim()).filter(Boolean);
    }
    return out;
  };

  const finish = async (c: Connection) => {
    setConn(c);
    try { setTest(await connApi.test(c.id)); } catch (e) { setTest({ status: "failed", latency_ms: 0, account_label: null, granted_capabilities: [], error_code: "request_failed" }); setErr(errText(e)); }
    setStep(5);
  };

  /** MCP server with a company login (OAuth): the connection is created without a key, then the admin is sent to the
   *  company's login and comes back to the connection (the tools are listed there). One login per connection: when both
   *  modes are ticked the second one waits, as a connection that still has to be connected. */
  const authorizeMcpLogin = async () => {
    if (!prov || !mcp.probe) return;
    const e = validateMcp(mcp);
    const drafted = oauthDraftError(mcp.probe, mcp.oauth_scopes, mcp.oauth_client_id);
    if (hasMcpErrors(e) || drafted) {
      setMcpShowErrors(true);
      setErr(t(drafted === "client_required" ? "mcpoauth.err.clientRequired" : drafted === "no_scopes" ? "mcpoauth.err.noScopes" : "conn.mcp.fix"));
      return;
    }
    const groups = mcpCapabilities(mcpRead, mcpAct);
    if (groups.length === 0) { setErr(t("conn.mcp.pickMode")); return; }
    setBusy(true); setErr(null);
    const clientSecret = secretRef.current?.value ?? "";
    if (secretRef.current) secretRef.current.value = ""; // wiped before the network; kept only in this call's local
    try {
      let first: Connection | null = null;
      for (const caps of groups) {
        const act = caps[0] === "mcp.act";
        const base: CreateConnectionInput = {
          provider: prov.id, kind: "oauth2", capabilities: caps, resource_scope: {}, source: draftToMcpSource(mcp), mode: "live",
          label: (label.trim() || t("conn.provider.mcp")) + (groups.length > 1 && act ? ` (${t("conn.mcp.actSuffix")})` : ""),
        };
        if (office) base.office_id = office;
        if (mcp.oauth_client_id.trim()) { base.oauth_client_id = mcp.oauth_client_id.trim(); if (clientSecret) base.oauth_client_secret = clientSecret; }
        const created = await connApi.create(base);
        first = first ?? created;
        if (act) setMcpAct(false); else setMcpRead(false); // already created: a retry must not duplicate it
      }
      await useConnections.getState().loadConnections();
      if (first) window.location.href = (await connApi.oauthStart(first.id)).auth_url;
    } catch (x) { setErr(t(`mcpoauth.err.${oauthErrorKey(errCode(x))}`)); setBusy(false); }
  };

  /** MCP server: one connection to read (the tools marked read-only) and/or one for actions (every call approved). */
  const authorizeMcp = async () => {
    if (!prov) return;
    if (mcp.login === "oauth" && mcp.probe) return authorizeMcpLogin();
    const e = validateMcp(mcp, { needTools: true });
    if (hasMcpErrors(e)) { setMcpShowErrors(true); setErr(t(e.tools && !e.base_url && !e.auth_name && !e.description ? "conn.mcp.discoverFirst" : "conn.mcp.fix")); return; }
    const groups = mcpCapabilities(mcpRead, mcpAct);
    if (groups.length === 0) { setErr(t("conn.mcp.pickMode")); return; }
    const key = mcp.no_key ? "" : (secretRef.current?.value ?? "");
    if (!mcp.no_key && !key) { setErr(t("conn.mcp.keyMissing")); return; }
    setBusy(true); setErr(null);
    if (secretRef.current) secretRef.current.value = ""; // wiped before the network; kept only in this call's local
    try {
      let first: Connection | null = null;
      for (const caps of groups) {
        const act = caps[0] === "mcp.act";
        const base: CreateConnectionInput = {
          provider: prov.id, kind: "api_key", capabilities: caps, resource_scope: {}, source: draftToMcpSource(mcp), mode: MOCK ? "simulated" : "live",
          label: (label.trim() || t("conn.provider.mcp")) + (groups.length > 1 && act ? ` (${t("conn.mcp.actSuffix")})` : ""),
        };
        if (office) base.office_id = office;
        const created = await connApi.create(mcp.no_key ? base : { ...base, secret: key });
        first = first ?? created;
        if (act) setMcpAct(false); else setMcpRead(false); // already created: a retry must not duplicate it
      }
      await useConnections.getState().loadConnections();
      if (first) await finish(first);
    } catch (x) { setErr(errText(x)); }
    finally { setBusy(false); }
  };

  const authorize = async () => {
    if (!prov) return;
    if (isMcp) return authorizeMcp();
    if (isCustom) {
      // validate before touching the key, so a typo in the source does not wipe what the owner pasted
      if (hasErrors(validateSource(src))) { setSrcShowErrors(true); setErr(t("conn.src.fixErrors")); return; }
      if (!simulated && !(secretRef.current?.value ?? "")) { setErr(t("conn.src.keyMissing")); return; }
    }
    if (isDb) {
      if (hasDbErrors(validateDb(db))) { setDbShowErrors(true); setErr(t("conn.db.fixErrors")); return; }
      const v = secretRef.current?.value ?? "";
      if (!simulated && !v) { setErr(t(db.mode === "url" ? "conn.db.urlMissing" : "conn.db.passwordMissing")); return; }
      if (!simulated && db.mode === "url" && !looksLikeConnString(v)) { setErr(t("conn.db.urlInvalid")); return; }
    }
    let whSecret = "";
    if (isWh) {
      if (hasWhErrors(validateWh(wh))) { setWhShowErrors(true); setErr(t("conn.wh.fixErrors")); setStep(2); return; }
      if (!simulated) {
        const { creds, error, wipe } = await takeWhCreds(whRefs, wh);
        if (error) { setWhCredErr(error); setErr(t("conn.wh.fixErrors")); return; }
        whSecret = buildWarehouseSecret(wh, creds);
        wipe(); // the secret leaves the DOM before the request is sent
      }
    }
    setBusy(true); setErr(null); setWhCredErr(null);
    // Read the secret values from the DOM, wipe the inputs, and only then talk to the network.
    const idVal = idRef.current?.value ?? "";
    const secretVal = secretRef.current?.value ?? "";
    if (secretRef.current) secretRef.current.value = "";
    const base: CreateConnectionInput = { provider: prov.id, kind: wantsOAuth ? "oauth2" : "api_key", label: label.trim() || t(`conn.provider.${prov.id}`), capabilities: caps, resource_scope: resourceScope() };
    if (office) base.office_id = office;
    if (isCustom) { base.source = draftToSource(src); base.mode = simulated ? "simulated" : "live"; }
    if (isDb) { base.database = draftToDatabase(db); base.mode = simulated ? "simulated" : "live"; }
    if (isWh) base.mode = simulated ? "simulated" : "live";
    try {
      let created: Connection;
      if (isDb) {
        // the password (or the whole connection string) is sent once and never kept: the server splits a string
        // and stores only the password, in the vault
        created = await dbApi.create(simulated ? base : db.mode === "url" ? { ...base, connection_string: secretVal } : { ...base, secret: secretVal });
      } else if (isWh) {
        created = await connApi.create(simulated ? base : { ...base, secret: whSecret });
      } else if (wantsOAuth) {
        created = await connApi.create({ ...base, oauth_client_id: idVal.trim(), oauth_client_secret: secretVal });
        const start = await connApi.oauthStart(created.id);
        if (MOCK) created = await connApi.oauthSimulateCallback(created.id, denyScope);
        else { window.location.href = start.auth_url; return; }
      } else {
        // simulated mode stores no secret: nothing is sent
        created = await connApi.create(isCustom && simulated ? base : { ...base, secret: secretVal });
      }
      await useConnections.getState().loadConnections();
      await finish(created);
    } catch (e) { setErr(isDb ? dbErrText(e) : isWh ? whErrText(e) : errText(e)); }
    finally { setBusy(false); }
  };

  const done = async () => {
    if (conn) {
      setBusy(true);
      try {
        // Optional assignment, only for read-only capabilities. Write access is granted from the permissions matrix (with confirmation).
        const grantCaps = conn.granted_capabilities.filter((c) => !prov?.capabilities.find((d) => d.id === c)?.side_effects);
        for (const a of assign) {
          const tools = isMcp ? scopeTools(assignTools[a] ?? null, toolsForCaps(conn.source?.tools ?? [], grantCaps)) : [];
          await connApi.putGrant(conn.id, a, tools.length ? { capabilities: grantCaps, resource_scope: { tools } } : { capabilities: grantCaps });
        }
      } catch (e) { setErr(errText(e)); setBusy(false); return; }
      await useConnections.getState().loadConnections();
    }
    onClose();
  };

  const canNext = (step === 2 && caps.length > 0 && label.trim().length > 0) || step === 3;

  return (
    <Modal onClose={onClose} testId="conn-wizard" wide>
      <div data-testid={`conn-wizard-step-${step}`} data-step={step}>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="font-display text-lg font-semibold">{t("conn.wizard.title")}</h2>
          <span className="text-[11px] font-semibold text-mute">{t("conn.wizard.step", isGeneric ? { n: step >= 4 ? step - 1 : step, total: STEPS - 1 } : { n: step, total: STEPS })}</span>
        </div>

        {step === 1 && (
          <div className="grid gap-2 sm:grid-cols-2">
            {/* the company's own MCP server is the main way to connect internal systems: it comes first and stands out */}
            {[...providers].sort((a, b) => Number(b.id === MCP) - Number(a.id === MCP)).map((p) => (
              <button key={p.id} type="button" disabled={!p.available} data-testid={`conn-catalog-card-${p.id}`} onClick={() => chooseProvider(p)}
                className={`rounded-xl border p-3 text-left transition hover:border-accent disabled:cursor-not-allowed disabled:opacity-50 ${p.id === MCP ? "border-accent bg-accent/5 sm:col-span-2" : "border-line bg-panel2"}`}>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold">{t(`conn.provider.${p.id}`)}</span>
                  {p.id === MCP && <span data-testid="conn-mcp-featured" className="rounded-full bg-accent px-2 text-[10px] font-semibold text-white">{t("conn.mcp.featured")}</span>}
                  {!p.available && <span className="rounded-full bg-line px-2 text-[10px] font-semibold text-mute">{t("conn.comingSoon", { phase: p.phase })}</span>}
                </div>
                <p className="mt-1 text-[11px] text-mute">{t(`conn.provider.${p.id}.desc`)}</p>
              </button>
            ))}
            {providers.length === 0 && <p className="text-xs text-mute">{t("conn.wizard.noProviders")}</p>}
          </div>
        )}

        {step === 2 && prov && isCustom && (
          <div data-testid="conn-src-form" className="space-y-3">
            <p className="text-xs text-mute">{t("conn.src.intro")}</p>
            <Field label={t("conn.wizard.label")}>
              <input data-testid="conn-label-input" className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)} maxLength={60} placeholder={t("conn.src.labelPlaceholder")} />
            </Field>
            {officeField}
            <SourceFields draft={src} setDraft={(fn) => setSrc(fn)} errors={srcErrors} />
            <p data-testid="conn-src-readonly-note" className="rounded-xl border border-line bg-panel2 px-3 py-2 text-[11px] text-mute">{t("conn.src.readOnlyNote")}</p>
          </div>
        )}

        {step === 2 && prov && isMcp && (
          <div data-testid="conn-mcp-form" className="space-y-3">
            <p className="text-xs text-mute">{t("conn.mcp.intro")}</p>
            <Field label={t("conn.wizard.label")}>
              <input data-testid="conn-label-input" className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)} maxLength={60} placeholder={t("conn.mcp.labelPlaceholder")} />
            </Field>
            {officeField}
            <McpFields draft={mcp} setDraft={(fn) => setMcp(fn)} errors={mcpErrors} keyRef={secretRef} office={office} />
            <div>
              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.mcp.modes")}</div>
              <div className="space-y-1.5">
                <label className="flex items-start gap-2 rounded-xl border border-line bg-panel2 px-3 py-2 text-xs">
                  <input type="checkbox" className="mt-0.5" data-testid="conn-mcp-mode-read" checked={mcpRead} onChange={(e) => setMcpRead(e.target.checked)} />
                  <span>{t("conn.mcp.modeRead")}</span>
                </label>
                <label className="flex items-start gap-2 rounded-xl border border-line bg-panel2 px-3 py-2 text-xs">
                  <input type="checkbox" className="mt-0.5" data-testid="conn-mcp-mode-act" checked={mcpAct} onChange={(e) => setMcpAct(e.target.checked)} />
                  <span>{t("conn.mcp.modeAct")}</span>
                </label>
              </div>
              <p className="mt-1 text-[11px] text-mute">{t("conn.mcp.modeNote")}</p>
              {mcp.login === "oauth" && mcp.probe && mcpRead && mcpAct && <p data-testid="conn-mcp-login-modes-note" className="mt-1 text-[11px] text-mute">{t("mcpoauth.modesNote")}</p>}
            </div>
            <Btn data-testid="conn-secret-submit" kind="primary" disabled={busy} onClick={authorize}>{busy ? t("conn.working") : t(mcp.login === "oauth" && mcp.probe ? "mcpoauth.connect" : "conn.mcp.save")}</Btn>
          </div>
        )}

        {step === 2 && prov && isDb && (
          <div data-testid="conn-db-form" className="space-y-3">
            <p className="text-xs text-mute">{t("conn.db.intro")}</p>
            <Field label={t("conn.wizard.label")}>
              <input data-testid="conn-label-input" className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)} maxLength={60} placeholder={t("conn.db.labelPlaceholder")} />
            </Field>
            {officeField}
            <DbFields draft={db} setDraft={(fn) => setDb(fn)} errors={dbErrors} />
            <DbReadOnlyNote />
          </div>
        )}

        {step === 2 && prov && isWh && (
          <div data-testid="conn-wh-form" className="space-y-3">
            <p className="text-xs text-mute">{t(`conn.wh.intro.${wh.kind}`)}</p>
            <Field label={t("conn.wizard.label")}>
              <input data-testid="conn-label-input" className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)} maxLength={60} />
            </Field>
            {officeField}
            <WhFields draft={wh} setDraft={(fn) => setWh(fn)} errors={whErrors} />
            <WhReadOnlyNote kind={wh.kind} />
          </div>
        )}

        {step === 2 && prov && !isGeneric && (
          <div className="space-y-3">
            <Field label={t("conn.wizard.label")}>
              <input data-testid="conn-label-input" className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)} maxLength={60} />
            </Field>
            {officeField}
            {prov.split_read_write && (
              <div>
                <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.wizard.profile")}</div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {(["read", "write"] as const).map((p) => (
                    <button key={p} type="button" data-testid={`conn-profile-${p}`} data-checked={profile === p} onClick={() => chooseProfile(p)}
                      className={`rounded-xl border p-2.5 text-left text-xs transition ${profile === p ? "border-accent bg-accent/10" : "border-line bg-panel2 hover:border-line-strong"}`}>
                      <b className="block text-[13px]">{t(`conn.profile.${p}`)}</b>
                      <span className="text-mute">{t(`conn.profile.${p}.desc`)}</span>
                    </button>
                  ))}
                </div>
                <p className="mt-1 text-[11px] text-mute">{t("conn.profile.separateNote")}</p>
              </div>
            )}
            <div>
              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.wizard.whatCanItDo")}</div>
              <p className="mb-2 text-[11px] text-mute">{t("conn.default_note")}</p>
              <div className="space-y-1.5">
                {visibleCaps(prov).map((c) => (
                  <label key={c.id} data-testid={`conn-cap-${c.id}`} data-checked={caps.includes(c.id)} data-risk={c.risk}
                    className={`flex cursor-pointer items-start gap-2 rounded-xl border px-3 py-2 text-xs ${caps.includes(c.id) ? "border-accent bg-accent/10" : "border-line bg-panel2"}`}>
                    <input type="checkbox" className="mt-0.5" checked={caps.includes(c.id)} onChange={() => toggleCap(c.id)} />
                    <span className="flex-1">
                      <b className="block text-[13px]">{t(`conn.cap.${c.id}`)}</b>
                      {c.side_effects && <span className="text-mute">{t(`conn.rev.${c.reversibility ?? "none"}`)}</span>}
                    </span>
                    <span className="rounded-full px-2 text-[10px] font-semibold uppercase" style={{ background: c.risk === "high" ? "#b4443c22" : c.risk === "medium" ? "#a8620822" : "#2f7d5522", color: c.risk === "high" ? "#b4443c" : c.risk === "medium" ? "#a86208" : "#2f7d55" }}>{t(`conn.risk.${c.risk}`)}</span>
                  </label>
                ))}
              </div>
              {hasWrite && <div data-testid="conn-write-warning" className="mt-2 rounded-xl border border-red-300 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">{t("conn.writeWarning")}</div>}
            </div>
          </div>
        )}

        {step === 3 && prov && (
          <div className="space-y-3">
            <p className="text-xs text-mute">{t("conn.wizard.resourcesHelp")}</p>
            {prov.resource_filters.length === 0 && <p className="rounded-xl border border-dashed border-line px-3 py-4 text-center text-xs text-mute">{t("conn.wizard.noFilters")}</p>}
            {prov.resource_filters.map((f) => (
              <Field key={f.key} label={t(`conn.filter.${f.key}`)} hint={t(f.type === "list" ? "conn.filter.listHint" : "conn.filter.numberHint")}>
                <input data-testid={`conn-resource-filter-${f.key}`} className={inputCls} type={f.type === "number" ? "number" : "text"} value={filters[f.key] ?? ""} onChange={(e) => setFilters((s) => ({ ...s, [f.key]: e.target.value }))} />
              </Field>
            ))}
          </div>
        )}

        {step === 4 && prov && (
          <div className="space-y-3">
            <p className="rounded-xl bg-panel2 px-3 py-2 text-xs text-mute">{t("conn.secretNote")}</p>
            {wantsOAuth ? (
              <>
                <p className="text-xs font-semibold">{t("conn.byoApp.title")}</p>
                <p className="text-[11px] text-mute">{t("conn.byoApp.help")}</p>
                <Field label={t("conn.byoApp.clientId")}>
                  <input ref={idRef} data-testid="conn-oauth-client-id" className={inputCls} autoComplete="off" spellCheck={false} />
                </Field>
                <Field label={t("conn.byoApp.clientSecret")}>
                  <input ref={secretRef} data-testid="conn-secret-input" data-sensitive type="password" autoComplete="new-password" data-1p-ignore data-lpignore="true" className={inputCls} />
                </Field>
                {MOCK && (
                  <label className="flex items-center gap-2 text-[11px] text-mute">
                    <input type="checkbox" data-testid="conn-sim-deny-scope" checked={denyScope} onChange={(e) => setDenyScope(e.target.checked)} />
                    {t("conn.mock.denyScope")}
                  </label>
                )}
                <Btn data-testid="conn-oauth-start" kind="primary" disabled={busy} onClick={authorize}>{busy ? t("conn.working") : t("conn.oauth.authorize")}</Btn>
              </>
            ) : isWh ? (
              <>
                <label className="flex items-start gap-2 text-xs">
                  <input type="checkbox" className="mt-0.5" data-testid="conn-wh-simulated" checked={simulated} disabled={!liveAvailable} onChange={(e) => setSimulated(e.target.checked)} />
                  <span>{t("conn.wh.simulated")}</span>
                </label>
                {!liveAvailable && <p className="text-[11px] text-mute">{t("conn.src.simulatedOnly")}</p>}
                {!simulated && <WhCredentialFields draft={wh} setDraft={(fn) => setWh(fn)} refs={whRefs} error={whCredErr} />}
                <Btn data-testid="conn-secret-submit" kind="primary" disabled={busy} onClick={authorize}>{busy ? t("conn.working") : t("conn.wh.saveAndTest")}</Btn>
              </>
            ) : isDb ? (
              <>
                {db.mode === "fields" && (
                  <label className="flex items-start gap-2 text-xs">
                    <input type="checkbox" className="mt-0.5" data-testid="conn-db-simulated" checked={simulated} disabled={!liveAvailable} onChange={(e) => setSimulated(e.target.checked)} />
                    <span>{t("conn.db.simulated")}</span>
                  </label>
                )}
                {!liveAvailable && <p className="text-[11px] text-mute">{t("conn.src.simulatedOnly")}</p>}
                {!simulated && (
                  <Field label={t(db.mode === "url" ? "conn.db.connString" : "conn.db.password")} hint={t(db.mode === "url" ? "conn.db.connStringHint" : "conn.db.passwordHint")}>
                    <input ref={secretRef} data-testid="conn-secret-input" data-sensitive type="password" autoComplete="new-password" data-1p-ignore data-lpignore="true" spellCheck={false}
                      className={`${inputCls} ${db.mode === "url" ? "font-mono" : ""}`} placeholder={db.mode === "url" ? "postgresql://user:****@host:5432/postgres" : ""} />
                  </Field>
                )}
                <Btn data-testid="conn-secret-submit" kind="primary" disabled={busy} onClick={authorize}>{busy ? t("conn.working") : t("conn.db.saveAndTest")}</Btn>
              </>
            ) : isCustom ? (
              <>
                <AuthStyleFields draft={src} setDraft={(fn) => setSrc(fn)} errors={srcErrors} />
                <label className="flex items-start gap-2 text-xs">
                  <input type="checkbox" className="mt-0.5" data-testid="conn-src-simulated" checked={simulated} disabled={!liveAvailable} onChange={(e) => setSimulated(e.target.checked)} />
                  <span>{t("conn.src.simulated")}</span>
                </label>
                {!liveAvailable && <p className="text-[11px] text-mute">{t("conn.src.simulatedOnly")}</p>}
                {!simulated && (
                  <Field label={t("conn.apiKey.label")}>
                    <input ref={secretRef} data-testid="conn-secret-input" data-sensitive type="password" autoComplete="new-password" data-1p-ignore data-lpignore="true" className={inputCls} />
                  </Field>
                )}
                <Btn data-testid="conn-secret-submit" kind="primary" disabled={busy} onClick={authorize}>{busy ? t("conn.working") : t("conn.apiKey.save")}</Btn>
              </>
            ) : (
              <>
                <Field label={t("conn.apiKey.label")}>
                  <input ref={secretRef} data-testid="conn-secret-input" data-sensitive type="password" autoComplete="new-password" data-1p-ignore data-lpignore="true" className={inputCls} />
                </Field>
                <Btn data-testid="conn-secret-submit" kind="primary" disabled={busy} onClick={authorize}>{busy ? t("conn.working") : t("conn.apiKey.save")}</Btn>
              </>
            )}
            <ErrorLine msg={err} />
          </div>
        )}

        {step === 5 && conn && prov && (
          <div className="space-y-3">
            <div data-testid="conn-test-result" data-status={test?.status ?? "pending"} className={`rounded-xl border px-3 py-2 text-xs font-semibold ${test?.status === "ok" ? "border-emerald-300 bg-emerald-50 text-emerald-700" : "border-red-300 bg-red-50 text-red-700"}`}>
              {test?.status === "ok" ? t("conn.test.ok", { ms: test.latency_ms, account: test.account_label ?? "—" }) : isDb ? dbTestText(test?.error_code) : isWh ? whTestText(test?.error_code) : t("conn.test.failed")}
            </div>
            <div data-testid="conn-granted-caps" className="text-xs">
              <b>{t("conn.test.granted")}: </b>{conn.granted_capabilities.map((c) => t(`conn.capShort.${c}`)).join(", ") || "—"}
              {conn.requested_capabilities.some((c) => !conn.granted_capabilities.includes(c)) && (
                <p className="mt-1 font-semibold text-amber-700">{t("conn.test.lessGranted", { caps: conn.requested_capabilities.filter((c) => !conn.granted_capabilities.includes(c)).map((c) => t(`conn.capShort.${c}`)).join(", ") })}</p>
              )}
            </div>
            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.wizard.assign")}</span>
                {assignable.length > 0 && (
                  <button type="button" data-testid="conn-assign-all" className="text-[11px] font-medium text-accent hover:underline"
                    onClick={() => setAssign(assign.length === assignable.length ? [] : [...assignable])}>
                    {assign.length === assignable.length ? t("conn.wizard.assignNone") : t("conn.wizard.assignAll")}
                  </button>
                )}
              </div>
              <p className="mb-2 text-[11px] text-mute">{t("conn.not_granted_note")} {hasWrite ? t("conn.wizard.assignWriteNote") : ""}</p>
              {office && <p data-testid="conn-assign-office-note" className="mb-2 text-[11px] text-mute">{t("conn.office.assignNote")}</p>}
              <div className="grid grid-cols-2 gap-1.5">
                {assignable.map((a) => (
                  <label key={a} className="flex items-center gap-2 rounded-xl border border-line bg-panel2 px-2 py-1 text-xs">
                    <input type="checkbox" data-testid={`conn-assign-${a}`} checked={assign.includes(a)} onChange={() => setAssign((s) => (s.includes(a) ? s.filter((x) => x !== a) : [...s, a]))} />
                    {agents[a]?.name ?? a}
                  </label>
                ))}
              </div>
              {isMcp && assign.length > 0 && (
                <div data-testid="conn-assign-tools" className="mt-3 space-y-2">
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.mcp.assignTools")}</div>
                  {assign.map((a) => (
                    <div key={a} className="rounded-xl border border-line bg-panel2 px-3 py-2">
                      <b className="mb-1 block text-xs">{agents[a]?.name ?? a}</b>
                      <ToolPicker testId={`conn-assign-tools-${a}`} picked={assignTools[a] ?? null} onChange={(p) => setAssignTools((s) => ({ ...s, [a]: p }))}
                        tools={toolsForCaps(conn.source?.tools ?? [], conn.granted_capabilities.filter((c) => !prov.capabilities.find((d) => d.id === c)?.side_effects))} />
                    </div>
                  ))}
                </div>
              )}
            </div>
            <ErrorLine msg={err} />
          </div>
        )}

        {step !== 4 && step !== 5 && step !== 1 && <div className="mt-4"><ErrorLine msg={err} /></div>}
        <div className="mt-5 flex items-center justify-between">
          <Btn onClick={step === 1 || step === 5 ? onClose : back} disabled={busy}>{step === 1 || step === 5 ? t("common.close") : t("common.back")}</Btn>
          {step >= 2 && step <= 3 && !(isMcp && step === 2) && <Btn data-testid="conn-wizard-next" kind="primary" disabled={!canNext} onClick={next}>{t("conn.wizard.next")}</Btn>}
          {step === 5 && <Btn data-testid="conn-wizard-done" kind="primary" disabled={busy || (isMcp && assign.some((a) => assignTools[a]?.length === 0))} onClick={done}>{t("conn.wizard.done")}</Btn>}
        </div>
      </div>
    </Modal>
  );
}
