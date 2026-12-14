"use client";
import { useRef, useState, type ReactNode, type RefObject } from "react";
import { useT, tr, trOr } from "@/lib/i18n";
import type { ConceptId } from "@/lib/conceptRegistry";
import { connApi, dbApi, errCode } from "@/lib/connections/api";
import { isDbErrorCode } from "@/lib/connections/dbSource";
import {
  buildWarehouseSecret, emptyWhDraft, hasWhErrors, isWarehouse, isWhOwnError, parseServiceAccount, validateWh, validateWhCreds, WH_AUTHS,
  type WhCredErrCode, type WhCreds, type WhDraft, type WhErrCode, type WhErrField, type WhErrors, type WhKind,
} from "@/lib/connections/whSource";
import { useConnections } from "@/lib/connections/store";
import type { Connection, DbResult, DbSchema } from "@/lib/connections/types";
import { Btn } from "../ui";
import { ConceptHelp } from "../concepts/ConceptHelp";
import { ErrorLine, errText, inputCls } from "./shared";
import { ResultTable, Tables } from "./DatabaseForm";

/** Forms of the cloud warehouses (Snowflake, BigQuery, Databricks SQL; read only). The person fills guided fields; the
 *  frontend builds the JSON secret the server expects (lib/connections/whSource.ts). The token, the private key and the
 *  service account file stay in uncontrolled inputs and are read once, when sending. */

type SetDraft = (fn: (d: WhDraft) => WhDraft) => void;

/** Text of an error of a warehouse call (wh_unreachable, reauth_required, sql_not_read_only...). */
export function whErrText(e: unknown): string {
  const code = errCode(e);
  if (isWhOwnError(code)) return tr(`conn.wh.err.${code}`);
  return isDbErrorCode(code) ? tr(`conn.db.err.${code}`) : errText(e);
}

/** Text of a failed connection test of a warehouse (the code says why). */
export function whTestText(code: string | undefined): string {
  if (code && isWhOwnError(code)) return tr(`conn.wh.err.${code}`);
  return code && isDbErrorCode(code) ? tr(`conn.db.err.${code}`) : trOr("conn.test.failed", "");
}

function FieldErr({ code, testId }: { code?: WhErrCode; testId?: string }) {
  const { t } = useT();
  if (!code) return null;
  return <span data-testid={testId} data-code={code} className="mt-1 block text-[11px] font-medium text-err">{t(`conn.wh.ferr.${code}`)}</span>;
}

/** A field with its «(?)» next to the label. */
function WhField({ label, help, hint, children }: { label: string; help: ConceptId; hint?: string; children: ReactNode }) {
  return (
    <div>
      <div className="mb-1 flex items-center gap-1">
        <span className="text-[11px] font-semibold uppercase tracking-wide text-mute">{label}</span>
        <ConceptHelp id={help} />
      </div>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-mute">{hint}</span>}
    </div>
  );
}

const mono = `${inputCls} font-mono`;
const plain = { autoComplete: "off", autoCapitalize: "none", spellCheck: false } as const;

/** Step 2 of the wizard (and the drawer editor): where the warehouse is and how the connection signs in. */
export function WhFields({ draft, setDraft, errors }: { draft: WhDraft; setDraft: SetDraft; errors: WhErrors | null }) {
  const { t } = useT();
  const set = (patch: Partial<WhDraft>) => setDraft((d) => ({ ...d, ...patch }));
  const txt = (field: keyof WhDraft, testId: string, placeholder = "") => (
    <input data-testid={testId} className={mono} {...plain} placeholder={placeholder} value={draft[field] as string} onChange={(e) => set({ [field]: e.target.value } as Partial<WhDraft>)} />
  );
  const err = (k: WhErrField) => <FieldErr code={errors?.[k]} testId={`conn-wh-err-${k}`} />;
  const k = draft.kind;
  return (
    <div className="space-y-3">
      {k === "snowflake" && (
        <>
          <WhField label={t("conn.wh.label.account")} help="whSfAccount" hint={t("conn.wh.hint.account")}>
            {txt("account", "conn-wh-account", "myorg-myaccount")}{err("account")}
          </WhField>
          <div className="grid gap-2 sm:grid-cols-2">
            <WhField label={t("conn.wh.label.role")} help="whSfRole">{txt("role", "conn-wh-role", "MYMLFLOW_READER")}{err("role")}</WhField>
            <WhField label={t("conn.wh.label.warehouse")} help="whSfWarehouse">{txt("warehouse", "conn-wh-warehouse", "ANALYTICS_WH")}{err("warehouse")}</WhField>
            <WhField label={t("conn.wh.label.database")} help="whSfDatabase">{txt("database", "conn-wh-database", "SALES")}{err("database")}</WhField>
            <WhField label={t("conn.wh.label.schema")} help="whSfDatabase">{txt("schema", "conn-wh-schema", "PUBLIC")}{err("schema")}</WhField>
          </div>
        </>
      )}
      {k === "bigquery" && (
        <>
          <WhField label={t("conn.wh.label.project")} help="whBqProject" hint={t("conn.wh.hint.project")}>
            {txt("project", "conn-wh-project", "my-project-123")}{err("project")}
          </WhField>
          <div className="grid gap-2 sm:grid-cols-2">
            <WhField label={t("conn.wh.label.dataset")} help="whBqDataset" hint={t("conn.wh.hint.dataset")}>{txt("dataset", "conn-wh-dataset", "sales")}{err("dataset")}</WhField>
            <WhField label={t("conn.wh.label.location")} help="whBqLocation" hint={t("conn.wh.hint.location")}>{txt("location", "conn-wh-location", "EU")}{err("location")}</WhField>
          </div>
        </>
      )}
      {k === "databricks" && (
        <>
          <WhField label={t("conn.wh.label.host")} help="whDbxHost" hint={t("conn.wh.hint.host")}>
            {txt("host", "conn-wh-host", "adb-1234567890.1.azuredatabricks.net")}{err("host")}
          </WhField>
          <WhField label={t("conn.wh.label.httpPath")} help="whDbxHttpPath" hint={t("conn.wh.hint.httpPath")}>
            {txt("httpPath", "conn-wh-http-path", "/sql/1.0/warehouses/abcdef0123456789")}{err("httpPath")}
          </WhField>
          <div className="grid gap-2 sm:grid-cols-2">
            <WhField label={t("conn.wh.label.catalog")} help="whDbxCatalog">{txt("catalog", "conn-wh-catalog", "main")}{err("catalog")}</WhField>
            <WhField label={t("conn.wh.label.schema")} help="whDbxCatalog">{txt("schema", "conn-wh-schema", "sales")}{err("schema")}</WhField>
          </div>
        </>
      )}
      {WH_AUTHS[k].length > 1 && (
        <div>
          <div className="mb-1 flex items-center gap-1">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.wh.auth.title")}</span>
            <ConceptHelp id={k === "snowflake" ? "whSfAuth" : "whBqCredential"} />
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {WH_AUTHS[k].map((a) => (
              <button key={a} type="button" data-testid={`conn-wh-auth-${a}`} data-checked={draft.auth === a} onClick={() => set({ auth: a })}
                className={`rounded-md border p-2.5 text-left text-xs transition ${draft.auth === a ? "border-accent bg-accent/10" : "border-line bg-panel2 hover:border-line-strong"}`}>
                <b className="block text-[13px]">{t(`conn.wh.auth.${a}`)}</b>
                <span className="text-mute">{t(`conn.wh.auth.${a}.desc`)}</span>
              </button>
            ))}
          </div>
        </div>
      )}
      {k === "snowflake" && draft.auth === "keypair" && (
        <WhField label={t("conn.wh.label.user")} help="whSfAuth" hint={t("conn.wh.hint.user")}>{txt("user", "conn-wh-user", "SVC_MYMLFLOW")}{err("user")}</WhField>
      )}
    </div>
  );
}

/** What every warehouse connection guarantees (shown in the wizard and the drawer). */
export function WhReadOnlyNote({ kind }: { kind: WhKind }) {
  const { t } = useT();
  return (
    <p data-testid="conn-wh-readonly-note" className="rounded-md border border-line bg-panel2 px-3 py-2 text-[11px] text-mute">
      {t("conn.wh.readOnlyNote")} {t(`conn.wh.minPermission.${kind}`)}
    </p>
  );
}

export interface WhCredRefs { token: RefObject<HTMLInputElement | null>; key: RefObject<HTMLTextAreaElement | null>; file: RefObject<HTMLInputElement | null> }
export function useWhCredRefs(): WhCredRefs {
  return { token: useRef<HTMLInputElement>(null), key: useRef<HTMLTextAreaElement>(null), file: useRef<HTMLInputElement>(null) };
}

/** Reads what the person typed in the secret inputs and checks it. Nothing is wiped here: the caller calls `wipe()` only
 *  once the check passed, so a typo does not lose what was pasted. */
export async function takeWhCreds(refs: WhCredRefs, d: WhDraft): Promise<{ creds: WhCreds; error: WhCredErrCode | null; wipe: () => void }> {
  const f = refs.file.current?.files?.[0];
  const creds: WhCreds = { token: refs.token.current?.value ?? "", privateKey: refs.key.current?.value ?? "", serviceAccountText: f ? await f.text() : "" };
  const wipe = () => {
    if (refs.token.current) refs.token.current.value = "";
    if (refs.key.current) refs.key.current.value = "";
    if (refs.file.current) refs.file.current.value = "";
  };
  return { creds, error: validateWhCreds(d, creds), wipe };
}

/** Credential inputs (step 4 of the wizard and the editor of the drawer). Uncontrolled: nothing here reaches React state
 *  except the e-mail of the chosen service account (not a secret) and the project it names. */
export function WhCredentialFields({ draft, setDraft, refs, error }: { draft: WhDraft; setDraft: SetDraft; refs: WhCredRefs; error?: WhCredErrCode | null }) {
  const { t } = useT();
  const [saEmail, setSaEmail] = useState<string | null>(null);
  const [saBad, setSaBad] = useState(false);
  const onFile = async (f?: File) => {
    setSaEmail(null); setSaBad(false);
    if (!f) return;
    const p = parseServiceAccount(await f.text());
    if (!p.ok) { setSaBad(true); return; }
    setSaEmail(p.clientEmail);
    if (p.projectId) setDraft((d) => (d.project.trim() ? d : { ...d, project: p.projectId }));
  };
  const secret = { "data-sensitive": true, autoComplete: "new-password", "data-1p-ignore": true, "data-lpignore": "true", spellCheck: false } as const;
  const help: ConceptId = draft.kind === "snowflake" ? (draft.auth === "keypair" ? "whSfAuth" : "whSfToken") : draft.kind === "bigquery" ? "whBqCredential" : "whDbxToken";
  return (
    <div data-testid="conn-wh-credential" className="space-y-1">
      {draft.auth === "keypair" && (
        <WhField label={t("conn.wh.cred.privateKey")} help={help} hint={t("conn.wh.cred.privateKeyHint")}>
          <textarea ref={refs.key} data-testid="conn-wh-private-key" {...secret} rows={5} placeholder="-----BEGIN PRIVATE KEY-----"
            className={`${mono} min-h-[96px] resize-y text-[11px]`} style={{ WebkitTextSecurity: "disc" } as React.CSSProperties} />
        </WhField>
      )}
      {draft.auth === "service_account" && (
        <WhField label={t("conn.wh.cred.file")} help={help} hint={t("conn.wh.cred.fileHint")}>
          <input ref={refs.file} data-testid="conn-wh-file" type="file" accept=".json,application/json" className={`${inputCls} file:mr-3 file:rounded file:border-0 file:bg-accent/10 file:px-2 file:py-1 file:text-xs file:font-semibold file:text-accent`}
            onChange={(e) => void onFile(e.target.files?.[0])} />
          {saEmail && <span data-testid="conn-wh-file-ok" className="mt-1 block text-[11px] font-medium text-emerald-700">{t("conn.wh.cred.fileChosen", { email: saEmail })}</span>}
          {saBad && <span data-testid="conn-wh-file-bad" className="mt-1 block text-[11px] font-medium text-err">{t("conn.wh.cerr.file_not_service_account")}</span>}
        </WhField>
      )}
      {(draft.auth === "oauth" || draft.auth === "token") && (
        <WhField label={t(draft.kind === "databricks" ? "conn.wh.cred.dbxToken" : "conn.wh.cred.personToken")} help={help} hint={t(`conn.wh.cred.tokenHint.${draft.kind}`)}>
          <input ref={refs.token} data-testid="conn-wh-token" data-sensitive type="password" autoComplete="new-password" data-1p-ignore data-lpignore="true" spellCheck={false} className={mono} />
        </WhField>
      )}
      {error && <span data-testid="conn-wh-cred-err" data-code={error} className="block text-[11px] font-medium text-err">{t(`conn.wh.cerr.${error}`)}</span>}
    </div>
  );
}

function Summary({ c }: { c: Connection }) {
  const { t } = useT();
  return (
    <div data-testid="conn-wh-summary" className="space-y-1">
      <p className="break-all font-mono text-[12px]">{c.account_label ?? "—"}</p>
      <p className="text-mute">{t(`conn.provider.${c.provider}`)} · {c.mode === "simulated" ? t("conn.mode.simulated") : t("conn.wh.summaryLive")}</p>
    </div>
  );
}

/** Drawer section of a warehouse connection: edit it, test it, see the tables it can read and run a test query. */
export function WarehouseSection({ c, canEdit }: { c: Connection; canEdit: boolean }) {
  const { t } = useT();
  const kind = (isWarehouse(c.provider) ? c.provider : "snowflake") as WhKind;
  const [draft, setDraftState] = useState<WhDraft | null>(null);
  const [showErr, setShowErr] = useState(false);
  const [credErr, setCredErr] = useState<WhCredErrCode | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<"" | "save" | "test" | "tables" | "query">("");
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  const [schemaName, setSchemaName] = useState("");
  const [schema, setSchema] = useState<DbSchema | null>(null);
  const [sql, setSql] = useState("");
  const [res, setRes] = useState<DbResult | null>(null);
  const refs = useWhCredRefs();
  const setDraft: SetDraft = (fn) => setDraftState((d) => (d ? fn(d) : d));
  const errors = showErr && draft ? validateWh(draft) : null;
  const active = c.status === "active";
  const live = c.mode === "live";

  const runTest = async () => {
    setBusy("test"); setErr(null); setTest(null);
    try {
      const r = await connApi.test(c.id);
      setTest(r.status === "ok" ? { ok: true, text: t("conn.test.ok", { ms: r.latency_ms, account: r.account_label ?? "—" }) } : { ok: false, text: whTestText(r.error_code) });
    } catch (x) { setErr(whErrText(x)); }
    finally { setBusy(""); }
  };
  const save = async () => {
    if (!draft) return;
    const bad = validateWh(draft);
    if (hasWhErrors(bad)) { setShowErr(true); setErr(t("conn.wh.fixErrors")); return; }
    const { creds, error, wipe } = await takeWhCreds(refs, draft);
    if (error) { setCredErr(error); setErr(t("conn.wh.fixErrors")); return; }
    const secret = buildWarehouseSecret(draft, creds);
    wipe();
    setBusy("save"); setErr(null); setCredErr(null);
    try {
      await connApi.rotate(c.id, secret);
      await useConnections.getState().loadConnections();
      setDraftState(null); setShowErr(false); setSchema(null); setRes(null);
      await runTest();
    } catch (x) { setErr(whErrText(x)); }
    finally { setBusy(""); }
  };
  const loadTables = async () => {
    setBusy("tables"); setErr(null);
    try { setSchema(await dbApi.schema(c.id, { schema: schemaName.trim() || undefined })); } catch (x) { setErr(whErrText(x)); }
    finally { setBusy(""); }
  };
  const run = async () => {
    setBusy("query"); setErr(null); setRes(null);
    try { setRes(await dbApi.query(c.id, sql)); } catch (x) { setErr(whErrText(x)); }
    finally { setBusy(""); }
  };
  const placeholder = kind === "bigquery" ? "SELECT * FROM sales.customers LIMIT 20" : "SELECT * FROM customers LIMIT 20";

  return (
    <section data-testid="conn-wh-section" className="space-y-3">
      <div>
        <div className="mb-1 flex items-center justify-between gap-2">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.wh.section")}</h3>
          {!draft && canEdit && live && <Btn data-testid="conn-wh-edit" onClick={() => { setDraftState(emptyWhDraft(kind)); setShowErr(false); setErr(null); setCredErr(null); }}>{t("conn.wh.edit")}</Btn>}
        </div>
        {!draft ? <Summary c={c} /> : (
          <div data-testid="conn-wh-editor" className="space-y-3">
            <p className="text-[11px] text-mute">{t("conn.wh.editNote")}</p>
            <WhFields draft={draft} setDraft={setDraft} errors={errors} />
            <WhCredentialFields draft={draft} setDraft={setDraft} refs={refs} error={credErr} />
            <div className="flex justify-end gap-2">
              <Btn data-testid="conn-wh-cancel" disabled={!!busy} onClick={() => { setDraftState(null); setShowErr(false); setErr(null); setCredErr(null); }}>{t("conn.src.cancel")}</Btn>
              <Btn data-testid="conn-wh-save" kind="primary" disabled={!!busy} onClick={save}>{busy === "save" ? t("conn.working") : t("conn.src.save")}</Btn>
            </div>
          </div>
        )}
      </div>
      <WhReadOnlyNote kind={kind} />
      {c.mode === "simulated" && <p className="text-[11px] text-mute">{t("conn.db.simulatedNote")}</p>}
      <div>
        <div className="flex items-center justify-between gap-2">
          <Btn data-testid="conn-wh-test" disabled={!canEdit || !!busy} onClick={runTest}>{busy === "test" ? t("conn.working") : t("conn.wh.test")}</Btn>
          {test && <span data-testid="conn-wh-test-result" data-ok={test.ok} className={`min-w-0 text-[11px] font-semibold ${test.ok ? "text-emerald-700" : "text-err"}`}>{test.text}</span>}
        </div>
      </div>
      <div>
        <div className="mb-1 flex items-center justify-between gap-2">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.db.tables")}</h3>
          <Btn data-testid="conn-wh-load-tables" disabled={!canEdit || !active || !!busy} onClick={loadTables}>{busy === "tables" ? t("conn.working") : schema ? t("conn.db.reloadTables") : t("conn.db.loadTables")}</Btn>
        </div>
        {kind !== "databricks" && (
          <input data-testid="conn-wh-schema-filter" className={`${mono} mb-1.5`} {...plain} placeholder={t(kind === "bigquery" ? "conn.wh.filter.dataset" : "conn.wh.filter.schema")}
            value={schemaName} onChange={(e) => setSchemaName(e.target.value)} />
        )}
        {schema ? <Tables schema={schema} /> : <p className="text-[11px] text-mute">{t("conn.wh.tablesHelp")}</p>}
      </div>
      <div>
        <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-mute">{t("conn.db.testQuery")}</h3>
        <p className="mb-1 text-[11px] text-mute">{t("conn.wh.testQueryHelp")}</p>
        <textarea data-testid="conn-wh-sql" className={`${inputCls} min-h-[72px] resize-y font-mono text-[12px]`} rows={3} spellCheck={false} maxLength={20000}
          placeholder={placeholder} value={sql} onChange={(e) => setSql(e.target.value)} />
        <div className="mt-1.5 flex justify-end">
          <Btn data-testid="conn-wh-run" kind="primary" disabled={!canEdit || !active || !sql.trim() || !!busy} onClick={run}>{busy === "query" ? t("conn.working") : t("conn.db.run")}</Btn>
        </div>
        {res && <div className="mt-2"><ResultTable res={res} /></div>}
      </div>
      <ErrorLine msg={err} />
    </section>
  );
}
