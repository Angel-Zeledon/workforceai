"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, trOr, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { connApi } from "@/lib/connections/api";
import type { Connection } from "@/lib/connections/types";
import { erpProfilesApi, type ErpProfile } from "@/lib/erpProfilesApi";
import { erpConnections, eventsOfProfile, profileName } from "@/lib/erpLogic";
import { TRIGGER_KINDS, triggersApi, type Trigger, type TriggerKind, type TriggerRun } from "@/lib/triggersApi";
import {
  draftOf, emptyTriggerDraft, hasSecret, kindKey, runReasonKey, toggleIn, triggerBody, triggerIssue, triggerPatch, triggerState, TRIGGER_LIMITS, type TriggerDraft,
} from "@/lib/triggersLogic";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

/** "Disparadores" of a department: events that start work by themselves (a signed notice from a system, an event of an
 *  ERP, a new file in a folder). The server decides who sees it (the leader of the department and direction); to anyone
 *  else the panel does not exist. */
export function TriggersPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [items, setItems] = useState<Trigger[] | null>(null);
  const [hidden, setHidden] = useState(false);
  const [conns, setConns] = useState<Connection[]>([]);
  const [profiles, setProfiles] = useState<ErpProfile[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [secret, setSecret] = useState<Trigger | null>(null);

  const load = useCallback(() => {
    triggersApi.list(officeId).then((r) => { setItems(r.triggers); setError(null); })
      .catch((e) => { if ((e as { status?: number })?.status === 404) setHidden(true); else setError(errorText(e, { fallbackKey: "trg.err.load" })); });
  }, [officeId]);
  useEffect(load, [load]);
  useEffect(() => {
    connApi.list().then((l) => setConns(erpConnections(l))).catch(() => setConns([]));
    erpProfilesApi.list().then(setProfiles).catch(() => setProfiles([]));
  }, []);

  if (hidden) return null;
  if (!items) return error ? <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div> : null;

  return (
    <section className="grid gap-3 rounded-lg border border-line px-3 py-3" data-testid="triggers-panel" aria-label={t("trg.title")}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-[13px] font-semibold text-ink">{t("trg.title")}</h3>
          <p className="mt-0.5 text-[12.5px] leading-snug text-mute">{t("trg.intro")}</p>
        </div>
        {!creating && <button type="button" data-testid="trg-new" className={btnPrimary} onClick={() => { setCreating(true); setEditing(null); }}>{t("trg.new")}</button>}
      </div>
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
      {creating && (
        <TriggerForm conns={conns} profiles={profiles} onCancel={() => setCreating(false)}
          onSave={async (d) => {
            const made = await triggersApi.create(officeId, triggerBody(d));
            setCreating(false); load();
            if (made.secret) setSecret(made);
          }} />
      )}
      {items.length === 0 && !creating && <p data-testid="trg-empty" className="rounded-lg border border-dashed border-line px-3 py-4 text-center text-[12.5px] text-mute">{t("trg.empty")}</p>}
      <ul className="grid gap-2">
        {items.map((tr) => (
          <TriggerCard key={tr.id} tr={tr} conns={conns} profiles={profiles} editing={editing === tr.id}
            onEdit={(on) => { setEditing(on ? tr.id : null); if (on) setCreating(false); }} onChanged={load} onSecret={setSecret} />
        ))}
      </ul>
      {secret && <SecretDialog tr={secret} onClose={() => setSecret(null)} />}
    </section>
  );
}

function TriggerCard({ tr, conns, profiles, editing, onEdit, onChanged, onSecret }: {
  tr: Trigger; conns: Connection[]; profiles: ErpProfile[]; editing: boolean; onEdit: (on: boolean) => void; onChanged: () => void; onSecret: (t: Trigger) => void;
}) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmDel, setConfirmDel] = useState(false);
  const [runs, setRuns] = useState<TriggerRun[] | null>(null);
  const [showRuns, setShowRuns] = useState(false);
  const state = triggerState(tr);
  const conn = conns.find((c) => c.id === tr.connection_id);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await fn(); onChanged(); } catch (e) { setError(errorText(e, { fallbackKey: "trg.err.save" })); } finally { setBusy(false); }
  };
  const loadRuns = useCallback(() => { triggersApi.runs(tr.id).then(setRuns).catch((e) => setError(errorText(e, { fallbackKey: "trg.err.runs" }))); }, [tr.id]);
  useEffect(() => { if (showRuns) loadRuns(); }, [showRuns, loadRuns]);

  const badge = state === "paused" ? "bg-amber-50 text-amber-800" : state === "on" ? "bg-emerald-50 text-emerald-700" : "bg-panel2 text-mute";
  return (
    <li className="grid gap-2 rounded-lg border border-line bg-panel px-3 py-2.5" data-testid={`trg-${tr.id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] font-semibold text-ink">{tr.name}</span>
            <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${badge}`}>{t(`trg.state.${state}`)}</span>
          </div>
          <div className="text-[12px] text-mute">
            {t(kindKey(tr.kind))}
            {tr.kind === "connector_event" && conn ? ` · ${conn.label}${conn.source?.profile ? ` (${profileName(profiles, conn.source.profile) || ""})` : ""}` : ""}
            {tr.kind === "folder" && tr.folder_path ? ` · ${tr.folder_path}` : ""}
            {" · "}{tr.last_fired_at ? t("trg.lastFired", { when: fmtDateTime(tr.last_fired_at) }) : t("trg.neverFired")}
          </div>
        </div>
        <label className="flex cursor-pointer items-center gap-2 text-[12.5px] text-ink">
          <input type="checkbox" role="switch" data-testid={`trg-switch-${tr.id}`} checked={tr.enabled && !tr.paused_reason} disabled={busy || !!tr.paused_reason}
            onChange={(e) => void act(() => triggersApi.update(tr.id, { enabled: e.target.checked }))} />
          {t("trg.active")}
        </label>
      </div>
      {tr.paused_reason && (
        <div role="alert" data-testid={`trg-paused-${tr.id}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-900">
          <span>{t(tr.paused_reason === "loop_suspected" ? "trg.paused.loop" : "trg.paused.other")}</span>
          <button type="button" data-testid={`trg-resume-${tr.id}`} disabled={busy} className={btnPrimary} onClick={() => void act(() => triggersApi.update(tr.id, { enabled: true }))}>{t("trg.resume")}</button>
        </div>
      )}
      {!editing && <p className="whitespace-pre-wrap text-[12.5px] leading-snug text-ink2">{tr.instruction}</p>}
      {editing && (
        <TriggerForm initial={tr} conns={conns} profiles={profiles} onCancel={() => onEdit(false)}
          onSave={async (d) => { const p = triggerPatch(tr, d); if (Object.keys(p).length) await triggersApi.update(tr.id, p); onEdit(false); onChanged(); }} />
      )}
      <div className="flex flex-wrap gap-2">
        {!editing && <button type="button" className={btnGhost} onClick={() => onEdit(true)}>{t("trg.edit")}</button>}
        <button type="button" data-testid={`trg-runs-${tr.id}`} aria-expanded={showRuns} className={btnGhost} onClick={() => setShowRuns((s) => !s)}>{showRuns ? t("trg.runs.hide") : t("trg.runs.show")}</button>
        {hasSecret(tr.kind) && <button type="button" data-testid={`trg-rotate-${tr.id}`} disabled={busy} className={btnGhost}
          onClick={() => void act(async () => { const r = await triggersApi.rotate(tr.id); if (r.secret) onSecret(r); })}>{t("trg.rotate")}</button>}
        {!confirmDel
          ? <button type="button" className={btnDanger} onClick={() => setConfirmDel(true)}>{t("trg.delete")}</button>
          : (
            <span className="flex flex-wrap items-center gap-2 text-[12.5px] text-ink" role="alertdialog" aria-label={t("trg.delete.ask", { name: tr.name })}>
              {t("trg.delete.ask", { name: tr.name })}
              <button type="button" data-testid={`trg-delete-yes-${tr.id}`} disabled={busy} className={btnDanger} onClick={() => void act(() => triggersApi.remove(tr.id))}>{t("trg.delete.yes")}</button>
              <button type="button" className={btnGhost} onClick={() => setConfirmDel(false)}>{t("trg.cancel")}</button>
            </span>
          )}
      </div>
      {hasSecret(tr.kind) && tr.secret_hint && <p className="text-[11.5px] text-mute">{t("trg.keyHint", { hint: tr.secret_hint })}</p>}
      {showRuns && (
        <ul className="grid gap-1" data-testid={`trg-runs-list-${tr.id}`}>
          {!runs && <li className="text-[12px] text-mute">{t("org.loading")}</li>}
          {runs && runs.length === 0 && <li className="text-[12px] text-mute">{t("trg.runs.empty")}</li>}
          {runs?.map((r) => (
            <li key={r.id} className="rounded-md bg-panel2/60 px-2.5 py-1.5 text-[12px] text-ink2">
              <span className="font-semibold">{fmtDateTime(r.at)}</span>{" · "}
              {r.status === "started" ? t("trg.run.started") : `${t("trg.run.skipped")}: ${t(runReasonKey(r.reason) || "trg.reason.unknown")}`}
            </li>
          ))}
        </ul>
      )}
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
    </li>
  );
}

function TriggerForm({ initial, conns, profiles, onSave, onCancel }: {
  initial?: Trigger; conns: Connection[]; profiles: ErpProfile[]; onSave: (d: TriggerDraft) => Promise<void>; onCancel: () => void;
}) {
  const { t } = useT();
  const [d, setD] = useState<TriggerDraft>(initial ? draftOf(initial) : emptyTriggerDraft());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(false);
  const set = (p: Partial<TriggerDraft>) => setD((x) => ({ ...x, ...p }));
  const issue = triggerIssue(d);
  const conn = conns.find((c) => c.id === d.connection_id);
  const events = eventsOfProfile(profiles, conn?.source?.profile);
  const editing = !!initial;
  const kinds: TriggerKind[] = TRIGGER_KINDS;

  const submit = async () => {
    setShown(true);
    if (issue) return;
    setBusy(true); setError(null);
    try { await onSave(d); } catch (e) { setError(errorText(e, { fallbackKey: "trg.err.save" })); setBusy(false); }
  };
  return (
    <div className="grid gap-2 rounded-lg border border-[#0A66C2]/40 bg-panel2/40 px-3 py-3" data-testid="trg-form">
      {!editing && (
        <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("trg.f.kind")}
          <select className={inputCls} value={d.kind} data-testid="trg-kind" onChange={(e) => set({ kind: e.target.value as TriggerKind, connection_id: "", event_types: [] })}>
            {kinds.map((k) => <option key={k} value={k}>{t(kindKey(k))}</option>)}
          </select>
          <span className="text-[11.5px] font-normal text-mute">{t(`trg.kind.${d.kind}.help`)}</span>
        </label>
      )}
      <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("trg.f.name")}
        <input className={inputCls} value={d.name} maxLength={TRIGGER_LIMITS.name} data-testid="trg-name" onChange={(e) => set({ name: e.target.value })} />
      </label>
      <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("trg.f.instruction")}
        <textarea className={`${inputCls} resize-y`} rows={3} value={d.instruction} data-testid="trg-instruction" placeholder={t("trg.f.instruction.ph")} onChange={(e) => set({ instruction: e.target.value })} />
      </label>
      {d.kind === "folder" && (
        <>
          <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("trg.f.folder")}
            <input className={inputCls} value={d.folder_path} data-testid="trg-folder" placeholder="/Facturas" onChange={(e) => set({ folder_path: e.target.value })} />
          </label>
          <label className="flex items-start gap-2 text-[12.5px] text-ink">
            <input type="checkbox" className="mt-1" checked={d.allow_agent_events} onChange={(e) => set({ allow_agent_events: e.target.checked })} />
            <span>{t("trg.f.agents")}<span className="block text-[11.5px] text-mute">{t("trg.f.agents.help")}</span></span>
          </label>
        </>
      )}
      {d.kind === "connector_event" && (
        <>
          {!editing && (
            <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("trg.f.erp")}
              <select className={inputCls} value={d.connection_id} data-testid="trg-conn" onChange={(e) => set({ connection_id: e.target.value, event_types: [] })}>
                <option value="">{t("trg.f.erp.pick")}</option>
                {conns.map((c) => <option key={c.id} value={c.id}>{c.label} · {profileName(profiles, c.source?.profile)}</option>)}
              </select>
              {conns.length === 0 && <span className="text-[11.5px] font-normal text-mute">{t("trg.f.erp.none")}</span>}
            </label>
          )}
          {(editing || d.connection_id) && (
            <fieldset className="grid gap-1">
              <legend className="text-[12.5px] font-semibold text-ink">{t("trg.f.events")}</legend>
              {(editing ? Array.from(new Set([...events, ...d.event_types])) : events).map((ev) => (
                <label key={ev} className="flex items-center gap-2 text-[12.5px] text-ink">
                  <input type="checkbox" checked={d.event_types.includes(ev)} onChange={() => set({ event_types: toggleIn(d.event_types, ev) })} />
                  <span>{eventLabel(ev)}</span>
                </label>
              ))}
            </fieldset>
          )}
        </>
      )}
      <div className="grid grid-cols-2 gap-2">
        <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("trg.f.rate")}
          <input type="number" className={inputCls} min={TRIGGER_LIMITS.maxPerHour[0]} max={TRIGGER_LIMITS.maxPerHour[1]} value={d.max_per_hour} onChange={(e) => set({ max_per_hour: Number(e.target.value) })} />
        </label>
        <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("trg.f.cooldown")}
          <input type="number" className={inputCls} min={TRIGGER_LIMITS.cooldown[0]} max={TRIGGER_LIMITS.cooldown[1]} value={d.cooldown_seconds} onChange={(e) => set({ cooldown_seconds: Number(e.target.value) })} />
        </label>
      </div>
      <p className="text-[11.5px] text-mute">{t("trg.f.limits.help")}</p>
      {shown && issue && <div role="alert" data-testid="trg-issue" className="text-[12.5px] font-semibold text-red-600">{t(`trg.err.${issue}`)}</div>}
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
      <div className="flex gap-2">
        <button type="button" data-testid="trg-save" disabled={busy} className={btnPrimary} onClick={() => void submit()}>{busy ? t("rules.saving") : editing ? t("trg.save") : t("trg.create")}</button>
        <button type="button" disabled={busy} className={btnGhost} onClick={onCancel}>{t("trg.cancel")}</button>
      </div>
    </div>
  );
}

/** An ERP event id ("invoice.overdue") read as a phrase when the catalog has one; otherwise the id itself. */
function eventLabel(id: string): string {
  return trOr(`trg.event.${id}`, id);
}

/** The key of a signed trigger, shown once. The instructions are for the colleague who sets up the sending system. */
function SecretDialog({ tr, onClose }: { tr: Trigger; onClose: () => void }) {
  const { t } = useT();
  const [copied, setCopied] = useState(false);
  const [sure, setSure] = useState(false);
  const origin = typeof window !== "undefined" ? window.location.origin : "";
  const address = tr.event_path ? (tr.event_path.startsWith("http") ? tr.event_path : `${origin}${tr.event_path}`) : "";
  const copy = (text: string) => { void navigator.clipboard?.writeText(text).then(() => setCopied(true)).catch(() => setCopied(false)); };
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" data-testid="trg-secret">
      <div role="dialog" aria-modal="true" aria-label={t("trg.secret.title")} className="grid max-h-[90vh] w-full max-w-[520px] gap-3 overflow-y-auto rounded-xl bg-panel p-5 shadow-xl">
        <h3 className="text-[15px] font-semibold text-ink">{t("trg.secret.title", { name: tr.name })}</h3>
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[12.5px] font-semibold text-amber-900">{t("trg.secret.once")}</p>
        <div className="grid gap-1">
          <span className="text-[12px] font-semibold text-ink">{t("trg.secret.key")}</span>
          <div className="flex items-center gap-2">
            <code data-testid="trg-secret-value" className="min-w-0 flex-1 break-all rounded-lg border border-line bg-panel2 px-3 py-2 font-mono text-[12px]">{tr.secret}</code>
            <button type="button" className={btnGhost} onClick={() => copy(tr.secret ?? "")}>{copied ? t("trg.secret.copied") : t("trg.secret.copy")}</button>
          </div>
        </div>
        {address && (
          <div className="grid gap-1">
            <span className="text-[12px] font-semibold text-ink">{t("trg.secret.address")}</span>
            <code className="break-all rounded-lg border border-line bg-panel2 px-3 py-2 font-mono text-[12px]">{address}</code>
          </div>
        )}
        <div className="grid gap-1 text-[12.5px] leading-snug text-ink2">
          <span className="font-semibold text-ink">{t("trg.secret.forTech")}</span>
          <p>{t("trg.secret.step1")}</p>
          <p>{t("trg.secret.step2")}</p>
          <p>{t("trg.secret.step3")}</p>
          <p className="text-mute">{t("trg.secret.rotate")}</p>
        </div>
        <label className="flex items-center gap-2 text-[12.5px] text-ink">
          <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />{t("trg.secret.saved")}
        </label>
        <div><button type="button" data-testid="trg-secret-close" disabled={!sure} className={btnPrimary} onClick={onClose}>{t("trg.secret.close")}</button></div>
      </div>
    </div>
  );
}
