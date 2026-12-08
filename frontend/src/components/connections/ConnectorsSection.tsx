"use client";
/**
 * "Conectores de tu red": the company's IT installs a small program inside its network; it opens one outbound connection
 * to the platform and lets the agents use MCP servers that are not on the internet. An admin creates the connector here
 * and gets a one-time code (shown once) with the install commands for Windows and Linux; afterwards this list shows if it
 * is online, its version and when it was last seen. The list of internal addresses it may reach lives on the connector.
 */
import { useCallback, useEffect, useState } from "react";
import { API_URL } from "@/lib/config";
import { connectorsApi, ConnectorApiError } from "@/lib/connectorsApi";
import {
  canReissue, canRevoke, canRotate, installCommands, nameError, serverUrlOf, sortConnectors,
  type Connector, type CreatedConnector, type InstallSystem,
} from "@/lib/connectorsLogic";
import { errorText } from "@/lib/errors";
import { fmtDateTime, tr, useT } from "@/lib/i18n";
import { hasKey } from "@/lib/i18n-core";
import { Btn, Empty, Loading } from "../ui";
import { ErrorLine, Field, Modal, inputCls } from "./shared";

const origin = () => (typeof window === "undefined" ? "" : window.location.origin);

function errMsg(e: unknown): string {
  const code = e instanceof ConnectorApiError ? e.code : "request_failed";
  const key = `mcpnet.err.${code}`;
  return hasKey(key) ? tr(key) : errorText(e);
}

const STATE_CLS: Record<Connector["state"], string> = {
  online: "bg-emerald-50 text-emerald-700",
  offline: "bg-amber-50 text-amber-700",
  waiting: "bg-slate-500/10 text-ink2",
  revoked: "bg-err/10 text-err",
};

export function StatePill({ state }: { state: Connector["state"] }) {
  const { t } = useT();
  return <span data-testid="connector-state" data-state={state} className={`shrink-0 rounded-full px-2 py-[2px] text-[10px] font-semibold uppercase ${STATE_CLS[state]}`}>{t(`mcpnet.state.${state}`)}</span>;
}

function CodeBlock({ code, testId }: { code: string; testId: string }) {
  const { t } = useT();
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(code); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* clipboard blocked: the text is selectable */ }
  };
  return (
    <div className="rounded-lg border border-line bg-panel2">
      <div className="flex items-center justify-end border-b border-line px-3 py-1.5">
        <button type="button" data-testid={`${testId}-copy`} onClick={() => void copy()} className="text-[11px] font-medium text-accent hover:underline">{done ? t("mcpnet.copied") : t("mcpnet.copy")}</button>
      </div>
      <pre data-testid={testId} className="overflow-x-auto whitespace-pre px-3 py-2 font-mono text-[11px] leading-relaxed text-ink">{code}</pre>
    </div>
  );
}

/** The only moment the code is visible: after creating the connector or asking for a new code. */
function InstallOnce({ created, download, onClose }: { created: CreatedConnector; download: boolean; onClose: () => void }) {
  const { t } = useT();
  const [system, setSystem] = useState<InstallSystem>("linux");
  const server = serverUrlOf(created.server_url, API_URL, origin());
  return (
    <Modal onClose={onClose} testId="connector-install" wide>
      <h2 className="mb-1 font-display text-lg font-semibold">{t("mcpnet.once.title", { name: created.connector.name })}</h2>
      <p role="alert" className="mb-3 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs font-medium text-amber-800">
        {t("mcpnet.once.warning", { when: fmtDateTime(created.expires_at) })}
      </p>
      <div role="tablist" aria-label={t("mcpnet.once.system")} className="mb-2 inline-flex gap-1 rounded-lg border border-line bg-panel2 p-1">
        {(["linux", "windows"] as const).map((s) => (
          <button key={s} type="button" role="tab" aria-selected={system === s} data-testid={`connector-os-${s}`} onClick={() => setSystem(s)}
            className={`rounded-md px-3 py-1.5 text-xs font-semibold transition ${system === s ? "bg-panel text-ink shadow-soft" : "text-mute hover:text-ink"}`}>{t(`mcpnet.os.${s}`)}</button>
        ))}
      </div>
      <CodeBlock code={installCommands(system, server, created.token, download)} testId="connector-commands" />
      <ol className="mt-3 list-decimal space-y-1 pl-5 text-xs text-ink2">
        <li>{t("mcpnet.once.step1")}</li>
        <li>{t("mcpnet.once.step2")}</li>
        <li>{t("mcpnet.once.step3")}</li>
      </ol>
      {!download && <p data-testid="connector-no-download" className="mt-2 text-[11px] text-mute">{t("mcpnet.once.noDownload")}</p>}
      <p className="mt-2 text-[11px] text-mute">{t("mcpnet.once.outbound")}</p>
      <div className="mt-4 flex justify-end"><Btn kind="primary" data-testid="connector-install-done" onClick={onClose}>{t("mcpnet.once.done")}</Btn></div>
    </Modal>
  );
}

function NewConnector({ onClose, onCreated }: { onClose: () => void; onCreated: (c: CreatedConnector) => void }) {
  const { t } = useT();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const bad = nameError(name);
  const submit = async () => {
    if (bad) { setErr(t(`mcpnet.err.${bad}`)); return; }
    setBusy(true); setErr(null);
    try { onCreated(await connectorsApi.create(name.trim().replace(/\s+/g, " "))); } catch (e) { setErr(errMsg(e)); setBusy(false); }
  };
  return (
    <Modal onClose={onClose} testId="connector-new">
      <h2 className="mb-3 font-display text-lg font-semibold">{t("mcpnet.new.title")}</h2>
      <Field label={t("mcpnet.new.name")} hint={t("mcpnet.new.nameHint")}>
        <input data-testid="connector-name" className={inputCls} maxLength={80} autoFocus placeholder={t("mcpnet.new.namePh")} value={name}
          onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void submit(); }} />
      </Field>
      <div className="mt-3"><ErrorLine msg={err} /></div>
      <div className="mt-4 flex justify-end gap-2">
        <Btn onClick={onClose}>{t("mcpnet.cancel")}</Btn>
        <Btn kind="primary" data-testid="connector-create" disabled={busy || !!bad} onClick={() => void submit()}>{t("mcpnet.new.create")}</Btn>
      </div>
    </Modal>
  );
}

type Action = "rotate" | "reissue" | "revoke";

function ConnectorCard({ c, isAdmin, onChanged, onCode }: { c: Connector; isAdmin: boolean; onChanged: () => void; onCode: (x: CreatedConnector) => void }) {
  const { t } = useT();
  const [confirm, setConfirm] = useState<Action | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [rotated, setRotated] = useState(false);
  const run = async (a: Action) => {
    setBusy(true); setErr(null);
    try {
      if (a === "rotate") { await connectorsApi.rotate(c.id); setRotated(true); }
      else if (a === "reissue") onCode(await connectorsApi.token(c.id));
      else await connectorsApi.revoke(c.id);
      setConfirm(null); onChanged();
    } catch (e) { setErr(errMsg(e)); setConfirm(null); }
    finally { setBusy(false); }
  };
  const seen = c.last_seen_at ? t("mcpnet.lastSeen", { when: fmtDateTime(c.last_seen_at) }) : t("mcpnet.neverSeen");
  return (
    <div data-testid={`connector-card-${c.id}`} data-state={c.state} className={`ac-pop min-w-0 rounded-xl border border-line bg-panel p-4 shadow-pop ${c.state === "revoked" ? "opacity-60" : ""}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold">{c.name}</div>
          <div className="truncate text-[11px] text-mute">{c.state === "waiting" ? t("mcpnet.waitingHint") : seen}</div>
        </div>
        <StatePill state={c.state} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-mute">
        {c.version && <span>{t("mcpnet.version", { version: c.version })}</span>}
        {c.platform && <span>{c.platform}</span>}
        {c.cred_hint && <span>{t("mcpnet.keyHint", { hint: c.cred_hint })}</span>}
        {c.state === "waiting" && c.enrol_expires_at && <span>{t("mcpnet.expires", { when: fmtDateTime(c.enrol_expires_at) })}</span>}
      </div>
      {rotated && <p data-testid="connector-rotated" className="mt-2 text-[11px] font-medium text-emerald-700">{t("mcpnet.rotated")}</p>}
      <ErrorLine msg={err} />
      {confirm && (
        <div data-testid="connector-confirm" className="mt-3 rounded-md border border-err/30 bg-err/5 px-3 py-2 text-xs">
          <p className="mb-2 font-medium text-err">{t(`mcpnet.confirm.${confirm}`)}</p>
          <div className="flex gap-2">
            <Btn kind="danger" data-testid="connector-confirm-yes" disabled={busy} onClick={() => void run(confirm)}>{t(`mcpnet.action.${confirm}`)}</Btn>
            <Btn onClick={() => setConfirm(null)}>{t("mcpnet.cancel")}</Btn>
          </div>
        </div>
      )}
      {isAdmin && !confirm && c.state !== "revoked" && (
        <div className="mt-3 flex flex-wrap gap-2">
          {canRotate(c) && <Btn data-testid="connector-rotate" onClick={() => setConfirm("rotate")}>{t("mcpnet.action.rotate")}</Btn>}
          {canReissue(c) && <Btn data-testid="connector-reissue" onClick={() => setConfirm("reissue")}>{t("mcpnet.action.reissue")}</Btn>}
          {canRevoke(c) && <Btn kind="danger" data-testid="connector-revoke" onClick={() => setConfirm("revoke")}>{t("mcpnet.action.revoke")}</Btn>}
        </div>
      )}
    </div>
  );
}

export function ConnectorsSection({ isAdmin }: { isAdmin: boolean }) {
  const { t } = useT();
  const [items, setItems] = useState<Connector[] | null>(null);
  const [download, setDownload] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [code, setCode] = useState<CreatedConnector | null>(null);
  const load = useCallback(() => {
    connectorsApi.list().then((l) => { setItems(l.connectors); setDownload(l.download); setErr(null); }).catch((e) => { setItems((x) => x ?? []); setErr(errMsg(e)); });
  }, []);
  useEffect(() => {
    load();
    const id = window.setInterval(load, 10_000); // "waiting" turns into "online" by itself once IT has installed it
    return () => window.clearInterval(id);
  }, [load]);
  return (
    <div data-testid="connectors" className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 max-w-2xl">
          <h2 className="font-display text-base font-semibold">{t("mcpnet.title")}</h2>
          <p className="text-xs text-mute">{t("mcpnet.subtitle")}</p>
        </div>
        <Btn data-testid="connector-add" kind="primary" disabled={!isAdmin} onClick={() => setCreating(true)}>{t("mcpnet.add")}</Btn>
      </div>
      {!isAdmin && <p className="text-[11px] text-mute">{t("mcpnet.adminOnly")}</p>}
      <ErrorLine msg={err} />
      {items === null ? <Loading rows={2} /> : items.length === 0 ? <Empty>{t("mcpnet.empty")}</Empty> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {sortConnectors(items).map((c) => <ConnectorCard key={c.id} c={c} isAdmin={isAdmin} onChanged={load} onCode={setCode} />)}
        </div>
      )}
      {creating && <NewConnector onClose={() => setCreating(false)} onCreated={(c) => { setCreating(false); setCode(c); load(); }} />}
      {code && <InstallOnce created={code} download={download} onClose={() => setCode(null)} />}
    </div>
  );
}
