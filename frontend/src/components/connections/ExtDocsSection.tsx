"use client";
import { useCallback, useEffect, useState } from "react";
import { useT, fmtDateTime, trOr } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { extdocsApi } from "@/lib/extdocsApi";
import {
  EXT_AUTH_MODES, EXT_PROVIDERS, connectBody, errorId, formOf, formProblem, labelRows, shortId, sourceState, splitList,
  type ExtForm, type ExtProvider, type ExtSource, type ExtState,
} from "@/lib/extdocsLogic";
import { Btn, Empty } from "../ui";
import { ErrorLine, Field, inputCls, Modal, useViewer } from "./shared";
import { useConnOffices } from "./useConnOffices";

/** «Documentos de la empresa»: Microsoft 365 (SharePoint, OneDrive) and Google Drive are read where they live, with the
 *  permissions of each person. Only the platform administration connects and configures them (the server decides);
 *  everybody else sees the state. Texts: drives.*. */

const STATE_COLOR: Record<ExtState, string> = { off: "#5b6678", ok: "#2f7d55", problem: "#b4443c", syncing: "#0A66C2", waiting: "#a86208" };

function msgOf(e: unknown): string {
  const status = e instanceof ApiError ? e.status : undefined;
  const code = e instanceof ApiError ? e.code : undefined;
  return trOr(`drives.err.${errorId(code, status)}`, "");
}

function StateChip({ state }: { state: ExtState }) {
  const { t } = useT();
  const c = STATE_COLOR[state];
  return (
    <span data-testid="drives-state" data-state={state} className="inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-[2px] text-[10px] font-semibold uppercase tracking-wide" style={{ background: `${c}1a`, color: c }}>
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: c }} />
      {t(`drives.state.${state}`)}
    </span>
  );
}

function ConnectForm({ provider, source, onClose, onSaved }: { provider: ExtProvider; source: ExtSource; onClose: () => void; onSaved: (s: ExtSource[]) => void }) {
  const { t } = useT();
  const [f, setF] = useState<ExtForm>(() => formOf(source));
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof ExtForm) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  const sourceName = t(`drives.${provider}.name`);

  const submit = async () => {
    setErr(null);
    const problem = formProblem(provider, f, source.connected);
    if (problem) { setErr(t(`drives.form.problem.${problem}`)); return; }
    setBusy(true);
    try {
      onSaved(await extdocsApi.connect(provider, connectBody(provider, f)));
      setF((x) => ({ ...x, client_secret: "", service_account_json: "", oauth_client_secret: "" })); // the secret leaves the screen as soon as it is sent
      onClose();
    } catch (e) {
      setErr(msgOf(e) || t("drives.err.failed"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal onClose={onClose} testId="drives-form" wide>
      <form onSubmit={(e) => { e.preventDefault(); void submit(); }} className="space-y-3" autoComplete="off">
        <h2 className="font-display text-lg font-semibold">{t(source.connected ? "drives.form.titleChange" : "drives.form.titleNew", { name: sourceName })}</h2>
        <p className="text-xs text-mute">{t(`drives.form.help.${provider}`)}</p>
        {provider === "m365" ? (
          <>
            <Field label={t("drives.form.tenant")}><input data-testid="drives-tenant" className={`${inputCls} font-mono`} spellCheck={false} value={f.tenant_id} onChange={set("tenant_id")} /></Field>
            <Field label={t("drives.form.client")}><input data-testid="drives-client" className={`${inputCls} font-mono`} spellCheck={false} value={f.client_id} onChange={set("client_id")} /></Field>
            <Field label={t("drives.form.secret")} hint={source.connected ? t("drives.form.secretKeep") : undefined}>
              <input data-testid="drives-secret" data-sensitive type="password" autoComplete="new-password" className={`${inputCls} font-mono`} spellCheck={false}
                placeholder={source.connected ? "••••••••" : ""} value={f.client_secret} onChange={set("client_secret")} />
            </Field>
            <Field label={t("drives.form.sites")} hint={t("drives.form.sitesHint")}><textarea className={`${inputCls} font-mono`} rows={2} spellCheck={false} value={f.sites} onChange={set("sites")} /></Field>
            <Field label={t("drives.form.drives")} hint={t("drives.form.drivesHint")}><textarea className={`${inputCls} font-mono`} rows={2} spellCheck={false} value={f.drives} onChange={set("drives")} /></Field>
          </>
        ) : (
          <>
            <Field label={t("drives.form.syncUser")} hint={t("drives.form.syncUserHint")}><input data-testid="drives-user" className={inputCls} type="email" spellCheck={false} value={f.sync_user} onChange={set("sync_user")} /></Field>
            <Field label={t("drives.form.domain")} hint={t("drives.form.domainHint")}><input className={inputCls} spellCheck={false} value={f.domain} onChange={set("domain")} /></Field>
            <Field label={t("drives.form.key")} hint={source.connected ? `${t("drives.form.keyHint")} ${t("drives.form.secretKeep")}` : t("drives.form.keyHint")}>
              <textarea data-testid="drives-key" data-sensitive className={`${inputCls} font-mono`} rows={4} spellCheck={false} autoComplete="off" value={f.service_account_json} onChange={set("service_account_json")} />
            </Field>
            <Field label={t("drives.form.labelIds")} hint={t("drives.form.labelIdsHint")}><textarea className={`${inputCls} font-mono`} rows={2} spellCheck={false} value={f.label_ids} onChange={set("label_ids")} /></Field>
          </>
        )}
        <Field label={t("drives.mode.title")} hint={t(`drives.mode.${f.auth_mode}.help`)}>
          <select data-testid="drives-mode" className={inputCls} value={f.auth_mode} onChange={(e) => setF((x) => ({ ...x, auth_mode: e.target.value as ExtForm["auth_mode"] }))}>
            {EXT_AUTH_MODES.map((m) => <option key={m} value={m}>{t(`drives.mode.${m}`)}</option>)}
          </select>
        </Field>
        {provider === "google" && f.auth_mode !== "app_only" && (
          <>
            <Field label={t("drives.form.oauthClient")} hint={t("drives.form.oauthHint")}><input className={`${inputCls} font-mono`} spellCheck={false} value={f.oauth_client_id} onChange={set("oauth_client_id")} /></Field>
            <Field label={t("drives.form.oauthSecret")} hint={source.connected ? t("drives.form.secretKeep") : undefined}>
              <input data-sensitive type="password" autoComplete="new-password" className={`${inputCls} font-mono`} spellCheck={false} placeholder={source.connected ? "••••••••" : ""} value={f.oauth_client_secret} onChange={set("oauth_client_secret")} />
            </Field>
          </>
        )}
        <ErrorLine msg={err} />
        <div className="flex justify-end gap-2 pt-1">
          <Btn onClick={onClose}>{t("drives.form.cancel")}</Btn>
          <Btn kind="primary" type="submit" disabled={busy} data-testid="drives-save">{busy ? t("drives.form.saving") : t("drives.form.save")}</Btn>
        </div>
      </form>
    </Modal>
  );
}

function LabelsBlock({ source, canManage, onChange }: { source: ExtSource; canManage: boolean; onChange: (s: ExtSource[]) => void }) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const rows = labelRows(source.labels);
  const toggle = async (id: string) => {
    const allowed = new Set(source.labels.filter((l) => l.allowed).map((l) => l.id));
    if (allowed.has(id)) allowed.delete(id); else allowed.add(id);
    setBusy(true); setErr(null);
    try { onChange(await extdocsApi.setLabels(source.provider, [...allowed])); } catch (e) { setErr(msgOf(e) || t("drives.err.failed")); } finally { setBusy(false); }
  };
  return (
    <div className="mt-3 rounded-lg border border-line bg-panel2 p-3" data-testid={`drives-labels-${source.provider}`}>
      <h3 className="text-xs font-semibold">{t("drives.labels.title")}</h3>
      <p className="mt-0.5 text-[11px] text-mute">{t("drives.labels.help")}</p>
      {rows.length === 0 ? <p className="mt-2 text-[11px] text-mute">{t("drives.labels.none")}</p> : (
        <ul className="mt-2 space-y-1.5">
          {rows.map((l) => (
            <li key={l.id} className="flex items-center justify-between gap-2 text-xs">
              <span className="min-w-0 truncate"><span className="font-mono">{shortId(l.id)}</span> <span className="text-mute">· {t("drives.labels.count", { count: l.count })}</span></span>
              {canManage
                ? <button type="button" disabled={busy} data-testid="drives-label-toggle" aria-pressed={l.allowed} onClick={() => void toggle(l.id)}
                    className={`shrink-0 rounded-md border px-2 py-1 text-[11px] font-semibold transition ${l.allowed ? "border-accent bg-accent-soft text-accent" : "border-line-strong text-ink2 hover:border-accent"}`}>
                    {t(l.allowed ? "drives.labels.allowed" : "drives.labels.allow")}
                  </button>
                : <span className="shrink-0 text-[11px] text-mute">{t(l.allowed ? "drives.labels.allowed" : "drives.labels.blocked")}</span>}
            </li>
          ))}
        </ul>
      )}
      <ErrorLine msg={err} />
    </div>
  );
}

function GroupsBlock({ source }: { source: ExtSource }) {
  const { t } = useT();
  const { departments } = useConnOffices();
  const [office, setOffice] = useState("");
  const [text, setText] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const pick = async (id: string) => {
    setOffice(id); setMsg(null); setText("");
    if (!id) return;
    try { setText((await extdocsApi.groups(source.provider, id)).join("\n")); } catch (e) { setMsg({ ok: false, text: msgOf(e) || t("drives.err.failed") }); }
  };
  const save = async () => {
    setBusy(true); setMsg(null);
    try { setText((await extdocsApi.setGroups(source.provider, office, splitList(text))).join("\n")); setMsg({ ok: true, text: t("drives.groups.saved") }); }
    catch (e) { setMsg({ ok: false, text: msgOf(e) || t("drives.err.failed") }); }
    finally { setBusy(false); }
  };
  if (departments.length === 0) return null;
  return (
    <div className="mt-3 rounded-lg border border-line bg-panel2 p-3" data-testid={`drives-groups-${source.provider}`}>
      <h3 className="text-xs font-semibold">{t("drives.groups.title")}</h3>
      <p className="mt-0.5 text-[11px] text-mute">{t("drives.groups.help")}</p>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <Field label={t("drives.groups.office")}>
          <select className={inputCls} value={office} onChange={(e) => void pick(e.target.value)}>
            <option value="">{t("drives.groups.pick")}</option>
            {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
        </Field>
        {office && (
          <Field label={t("drives.groups.list")} hint={t("drives.groups.hint", { source: t(`drives.${source.provider}.name`) })}>
            <textarea className={`${inputCls} font-mono`} rows={3} spellCheck={false} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
        )}
      </div>
      {office && <div className="mt-2 flex items-center gap-2"><Btn onClick={() => void save()} disabled={busy}>{t("drives.groups.save")}</Btn>{msg && <span role={msg.ok ? "status" : "alert"} className={`text-[11px] font-medium ${msg.ok ? "text-emerald-700" : "text-err"}`}>{msg.text}</span>}</div>}
    </div>
  );
}

function SourceCard({ source, canManage, onChange }: { source: ExtSource; canManage: boolean; onChange: (s: ExtSource[]) => void }) {
  const { t } = useT();
  const p = source.provider;
  const state = sourceState(source);
  const [form, setForm] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<void>, okText?: string) => {
    setBusy(true); setNote(null);
    try { await fn(); if (okText) setNote({ ok: true, text: okText }); } catch (e) { setNote({ ok: false, text: msgOf(e) || t("drives.err.failed") }); } finally { setBusy(false); }
  };
  const name = t(`drives.${p}.name`);
  return (
    <div data-testid={`drives-card-${p}`} data-state={state} className="min-w-0 rounded-xl border border-line bg-panel p-3 shadow-pop sm:p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold">{name}</div>
          <div className="truncate text-[11px] text-mute">{t(`drives.${p}.sub`)}</div>
        </div>
        <StateChip state={state} />
      </div>
      {source.connected ? (
        <div className="mt-2 space-y-1 text-[11px] text-mute">
          <div>{source.last_sync ? t("drives.lastSync", { when: fmtDateTime(source.last_sync) }) : t("drives.neverSync")}</div>
          <div>{t("drives.stats", { indexed: source.indexed, excluded: source.excluded_by_label })}</div>
          <div data-testid="drives-people">{t(`drives.mode.${source.auth_mode ?? "prefer"}`)} · {t("drives.people", { count: source.people_connected ?? 0 })}</div>
          {source.last_error && <div role="alert" className="font-medium text-err">{trOr(`drives.err.${errorId(source.last_error)}`, t("drives.err.failed"))}</div>}
        </div>
      ) : <p className="mt-2 text-[11px] text-mute">{t(`drives.${p}.about`)}</p>}
      {canManage ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <Btn kind={source.connected ? "ghost" : "primary"} data-testid={`drives-connect-${p}`} onClick={() => setForm(true)}>{t(source.connected ? "drives.act.change" : "drives.act.connect")}</Btn>
          {source.connected && <Btn disabled={busy} onClick={() => void run(async () => { await extdocsApi.sync(p); onChange(await extdocsApi.sources()); }, t("drives.act.syncStarted"))}>{t("drives.act.sync")}</Btn>}
          {source.connected && <Btn disabled={busy} onClick={() => { if (window.confirm(t("drives.act.disconnectConfirm", { name }))) void run(async () => onChange(await extdocsApi.disconnect(p))); }}>{t("drives.act.disconnect")}</Btn>}
        </div>
      ) : <p className="mt-3 text-[11px] text-mute">{t("drives.adminOnly")}</p>}
      {note && <p role={note.ok ? "status" : "alert"} className={`mt-2 text-[11px] font-medium ${note.ok ? "text-emerald-700" : "text-err"}`}>{note.text}</p>}
      {source.connected && <LabelsBlock source={source} canManage={canManage} onChange={onChange} />}
      {source.connected && canManage && <GroupsBlock source={source} />}
      {form && <ConnectForm provider={p} source={source} onClose={() => setForm(false)} onSaved={onChange} />}
    </div>
  );
}

export function ExtDocsSection() {
  const { t } = useT();
  const { isAdmin } = useViewer();
  const [sources, setSources] = useState<ExtSource[] | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => {
    extdocsApi.sources().then((s) => { setSources(s); setFailed(false); }).catch(() => { setFailed(true); setSources((x) => x ?? []); });
  }, []);
  useEffect(() => { load(); }, [load]);
  // while a round runs the card refreshes by itself
  const syncing = !!sources?.some((s) => s.syncing);
  useEffect(() => {
    if (!syncing) return;
    const id = window.setInterval(load, 5000);
    return () => window.clearInterval(id);
  }, [syncing, load]);

  const list = EXT_PROVIDERS.map((p) => sources?.find((s) => s.provider === p)).filter((s): s is ExtSource => !!s);
  return (
    <section data-testid="drives-section">
      <div className="mb-3 min-w-0 max-w-2xl">
        <h2 className="font-display text-base font-semibold">{t("drives.section.title")}</h2>
        <p className="text-xs text-mute">{t("drives.section.help")}</p>
      </div>
      {failed && !isAdmin ? <Empty>{t("drives.adminOnly")}</Empty> : failed && list.length === 0 ? <Empty>{t("drives.loadErr")}</Empty> : (
        <div className="grid gap-3 md:grid-cols-2">
          {list.map((s) => <SourceCard key={s.provider} source={s} canManage={isAdmin} onChange={setSources} />)}
        </div>
      )}
    </section>
  );
}
