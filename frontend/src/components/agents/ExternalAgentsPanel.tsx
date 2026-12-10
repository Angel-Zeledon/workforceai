"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { extAgentsApi } from "@/lib/extAgentsApi";
import { ENDPOINT_TYPES, draftIssue, emptyDraft, extStateKey, sortExt, usd, type ExtAgent, type ExtDraft, type ExtList } from "@/lib/extAgentsLogic";
import { DATA_CATEGORIES, toggleData } from "@/lib/intakeLogic";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";
import { ExtNetPanel } from "./ExtNetPanel";

const STATE_TONE: Record<string, string> = { "ext.state.working": "text-emerald-700", "ext.state.killed": "text-red-600", "ext.state.paused": "text-amber-700" };

/** Inventory of the agents built on other platforms and registered here: platform, department, state, what they cost,
 *  with the leader's controls (pause, stop) and the registration form. Visible to leaders and the direction only. */
export function ExternalAgentsPanel({ offices }: { offices: { id: string; name: string }[] }) {
  const { t } = useT();
  const [data, setData] = useState<ExtList | null>(null);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<ExtDraft>(emptyDraft());
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => { extAgentsApi.list().then(setData).catch(() => setData(null)); }, []);
  useEffect(() => { load(); }, [load]);
  if (!data || (data.agents.length === 0 && !data.can_register)) return null;

  const run = async (fn: () => Promise<void>) => { setBusy(true); setError(""); try { await fn(); load(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } };
  const issue = draftIssue(draft);
  const mine = offices.filter((o) => data.manage_offices.includes(o.id));
  const submit = () => {
    setShow(true);
    if (issue) return;
    void run(async () => { await extAgentsApi.register(draft); setDraft(emptyDraft()); setOpen(false); setShow(false); });
  };
  const rows = sortExt(data.agents);
  return (
    <section className="grid gap-2 rounded-[10px] border border-line bg-panel px-3 py-2.5" data-testid="ext-agents">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-[13px] font-semibold">{t("ext.title")}</h2>
          <p className="text-[12px] text-mute">{t("ext.help")}</p>
        </div>
        {data.can_register && <button type="button" onClick={() => { setOpen(!open); setDraft(emptyDraft(mine[0]?.id)); }} data-testid="ext-register-open" className={btnGhost}>{t("ext.register")}</button>}
      </div>
      {open && (
        <div className="grid gap-2 rounded-[10px] border border-line bg-white p-3" data-testid="ext-register-form">
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="grid gap-1 text-[12px] font-semibold">{t("ext.f.name")}<input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} className={inputCls} data-testid="ext-name" /></label>
            <label className="grid gap-1 text-[12px] font-semibold">{t("ext.f.platform")}<input value={draft.platform} onChange={(e) => setDraft({ ...draft, platform: e.target.value })} placeholder={t("ext.f.platform.ph")} className={inputCls} data-testid="ext-platform" /></label>
            <label className="grid gap-1 text-[12px] font-semibold">{t("ext.f.office")}
              <select value={draft.office_id} onChange={(e) => setDraft({ ...draft, office_id: e.target.value })} className={inputCls} data-testid="ext-office">{mine.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select></label>
            <label className="grid gap-1 text-[12px] font-semibold">{t("ext.f.type")}
              <select value={draft.endpoint_type} onChange={(e) => setDraft({ ...draft, endpoint_type: e.target.value as ExtDraft["endpoint_type"] })} className={inputCls} data-testid="ext-type">{ENDPOINT_TYPES.map((k) => <option key={k} value={k}>{t(`ext.type.${k}`)}</option>)}</select></label>
          </div>
          <label className="grid gap-1 text-[12px] font-semibold">{t("ext.f.url")}<input value={draft.endpoint_url} onChange={(e) => setDraft({ ...draft, endpoint_url: e.target.value })} placeholder="https://" className={inputCls} data-testid="ext-url" /></label>
          {draft.endpoint_type === "mcp" && <label className="grid gap-1 text-[12px] font-semibold">{t("ext.f.tool")}<input value={draft.tool} onChange={(e) => setDraft({ ...draft, tool: e.target.value })} className={inputCls} /></label>}
          <label className="grid gap-1 text-[12px] font-semibold">{t("ext.f.secret")}<input type="password" autoComplete="off" value={draft.secret} onChange={(e) => setDraft({ ...draft, secret: e.target.value })} className={inputCls} /><span className="text-[11px] font-normal text-mute">{t("ext.f.secret.hint")}</span></label>
          <label className="grid gap-1 text-[12px] font-semibold">{t("ext.f.purpose")}<textarea rows={2} value={draft.purpose} onChange={(e) => setDraft({ ...draft, purpose: e.target.value })} className={inputCls} /></label>
          <fieldset className="flex flex-wrap gap-x-4 gap-y-1"><legend className="text-[12px] font-semibold">{t("ext.f.data")}</legend>
            {DATA_CATEGORIES.map((c) => <label key={c} className="flex items-center gap-1.5 text-[12.5px]"><input type="checkbox" checked={draft.data.includes(c)} onChange={() => setDraft({ ...draft, data: toggleData(draft.data, c) })} />{t(`intake.data.${c}`)}</label>)}
          </fieldset>
          {show && issue && <p role="alert" className="text-[12px] font-semibold text-red-600">{t(`ext.issue.${issue}`)}</p>}
          <div><button type="button" disabled={busy} onClick={submit} data-testid="ext-register-send" className={btnPrimary}>{t("ext.register.send")}</button></div>
        </div>
      )}
      {rows.length === 0 ? <p className="text-[12.5px] text-mute">{t("ext.empty")}</p> : (
        <ul className="grid gap-1.5" data-testid="ext-list">
          {rows.map((a) => <ExtRow key={a.id} a={a} busy={busy} run={run} />)}
        </ul>
      )}
      {error && <p role="alert" className="text-[12px] font-semibold text-red-600">{error}</p>}
      <ExtNetPanel />
    </section>
  );
}

function ExtRow({ a, busy, run }: { a: ExtAgent; busy: boolean; run: (fn: () => Promise<void>) => Promise<void> }) {
  const { t } = useT();
  const key = extStateKey(a);
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-line bg-white px-3 py-2" data-testid="ext-row">
      <div className="min-w-0">
        <p className="truncate text-[13px] font-semibold">{a.name} <span className="font-normal text-mute">· {a.platform}</span></p>
        <p className="text-[12px] text-mute">
          {a.office_name} · {a.owner_name || t("intake.responsible.none")} · <span className={`font-semibold ${STATE_TONE[key] ?? "text-ink2"}`}>{t(key)}</span> · {t(`ext.type.${a.endpoint_type}`)}
          {" · "}{t("ext.spend", { calls: a.month_calls, usd: usd(a.month_spend_usd) })}
          {a.pending_calls > 0 && <span className="font-semibold text-amber-700"> · {t("ext.pending", { n: a.pending_calls })}</span>}
        </p>
      </div>
      <div className="flex flex-wrap gap-1.5">
        {a.can_decide && <button type="button" disabled={busy} onClick={() => void run(() => extAgentsApi.decide(a.id, true, ""))} className={btnPrimary}>{t("intake.approve")}</button>}
        {a.can_manage && !a.killed && <button type="button" disabled={busy} onClick={() => void run(() => extAgentsApi.pause(a.id, !a.paused))} className={btnGhost}>{t(a.paused ? "ext.resume" : "ext.pause")}</button>}
        {a.can_manage && !a.killed && <button type="button" disabled={busy} onClick={() => void run(() => extAgentsApi.kill(a.id))} className={btnDanger}>{t("ext.kill")}</button>}
        {a.killed && a.can_revive && <button type="button" disabled={busy} onClick={() => void run(() => extAgentsApi.revive(a.id))} className={btnGhost}>{t("ext.revive")}</button>}
      </div>
    </li>
  );
}
