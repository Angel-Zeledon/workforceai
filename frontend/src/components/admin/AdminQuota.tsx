"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { personQuotaApi } from "@/lib/personQuotaApi";
import { deptField, fieldOf, isDirty, money, originOf, parseAmount, quotaBar, toneOf, type QuotaDept, type QuotaPerson } from "@/lib/personQuotaLogic";
import { useNeedsYou } from "@/lib/needsYou";
import { alertsText, parseAlerts } from "@/lib/budgetCapsLogic";
import { Btn } from "../ui";
import { inputCls, Notice, Panel, tdCls, thCls, useErrText, useLoad } from "./AdminParts";
import { useAssistForm } from "@/lib/uiActions/useAssistForm";

const TONE = { mute: "text-mute", ok: "text-ok", warn: "text-warn font-semibold", err: "text-err font-semibold" } as const;
const BAR = { mute: "bg-line", ok: "bg-accent", warn: "bg-warn", err: "bg-err" } as const;

function PersonRow({ p, onDone, onError }: { p: QuotaPerson; onDone: () => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const [v, setV] = useState(fieldOf(p));
  const parsed = parseAmount(v, true);
  const dirty = isDirty(p, v);
  const tone = toneOf(p.state);
  const save = async () => {
    if (!parsed.ok) return;
    try { await personQuotaApi.setPerson(p.user_id, parsed.value); onDone(); } catch (e) { onError(e); }
  };
  return (
    <tr data-testid="quota-person" data-state={p.state} className="border-t border-line align-top">
      <td className={tdCls}><b>{p.name || p.user_id}</b>{p.office_name && <span className="block text-[11px] text-mute">{p.office_name}</span>}</td>
      <td className={`${tdCls} whitespace-nowrap`}>{money(p.spent_usd)}</td>
      <td className={tdCls}>
        {p.state === "none" ? <span className="text-mute">{t("quota.none")}</span> : (
          <div className="w-28">
            <span className={`text-[12px] ${TONE[tone]}`}>{money(p.limit_usd)} · {p.used_pct}%</span>
            <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-line" aria-hidden><div className={`h-full ${BAR[tone]}`} style={{ width: `${quotaBar(p.used_pct)}%` }} /></div>
          </div>
        )}
      </td>
      <td className={tdCls}>
        {p.editable ? (
          <input aria-label={t("quota.fieldOf", { name: p.name || p.user_id })} className={inputCls} type="number" min={0} step="1"
            placeholder={t("quota.byDefault")} value={v} onChange={(e) => setV(e.target.value)} />
        ) : <span className="text-mute">{p.custom ? money(p.base_usd) : t("quota.byDefault")}</span>}
      </td>
      <td className={tdCls}>{p.editable && <Btn kind="primary" disabled={!dirty} onClick={save}>{t("adm.spend.save")}</Btn>}</td>
    </tr>
  );
}

/** What each account of a department may spend per month today, and who set it. */
export function DeptLimitNow({ d, all }: { d: QuotaDept; all: QuotaDept[] }) {
  const { t } = useT();
  const o = originOf(d, all);
  return (
    <>
      {d.effective_usd > 0 ? money(d.effective_usd) : <span className="text-mute">{t("quota.none")}</span>}
      <span className="block text-[11px] text-mute">{o.kind === "above" && !o.name ? t("quota.from.aboveUnnamed") : t(`quota.from.${o.kind}`, { name: o.kind === "above" ? o.name : "" })}</span>
    </>
  );
}

/** The department's own limit, for an administrator (empty = follow the one above or the company's). */
export function DeptLimitInput({ d, onDone, onError }: { d: QuotaDept; onDone: () => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const own = deptField(d);
  const [v, setV] = useState(fieldOf(own));
  const parsed = parseAmount(v, true);
  const save = async () => {
    if (!parsed.ok) return;
    try { await personQuotaApi.setDepartment(d.office_id, parsed.value); onDone(); } catch (e) { onError(e); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input data-testid={`quota-dept-limit-${d.office_id}`} aria-label={t("quota.dept.fieldOf", { name: d.name })} className={`${inputCls} w-32`} type="number" min={0} step="1" placeholder={t("quota.dept.follow")} value={v} onChange={(e) => setV(e.target.value)} />
      <Btn kind="primary" data-testid={`quota-dept-save-${d.office_id}`} disabled={!isDirty(own, v)} onClick={save}>{t("adm.spend.save")}</Btn>
    </div>
  );
}

/** The monthly limit of each account of one department: an administrator changes it, its leader may ask for more. */
function DeptRow({ d, all, canEdit, onDone, onError }: { d: QuotaDept; all: QuotaDept[]; canEdit: boolean; onDone: () => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const [note, setNote] = useState<string | null>(null);
  const run = async (f: () => Promise<void>) => { try { await f(); onDone(); } catch (e) { onError(e); } };
  return (
    <tr data-testid={`quota-dept-${d.office_id}`} className="border-t border-line align-top">
      <td className={tdCls}><b>{d.name}</b></td>
      <td className={tdCls}><DeptLimitNow d={d} all={all} /></td>
      <td className={tdCls}>
        {canEdit ? (
          <DeptLimitInput d={d} onDone={onDone} onError={onError} />
        ) : d.asked ? <span data-testid={`quota-dept-asked-${d.office_id}`} className="text-mute">{t("quota.dept.asked")}</span>
          : note === null ? <Btn data-testid={`quota-dept-ask-${d.office_id}`} onClick={() => setNote("")}>{t("quota.dept.ask")}</Btn> : (
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-0 flex-1 basis-48 text-[12px] text-ink2">{t("quota.dept.why")}
                <input className={`${inputCls} mt-1 block w-full`} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></label>
              <Btn kind="primary" data-testid={`quota-dept-send-${d.office_id}`} onClick={() => run(() => personQuotaApi.askDepartment(d.office_id, note))}>{t("quota.dept.send")}</Btn>
            </div>
          )}
      </td>
    </tr>
  );
}

/** What each account spends against its monthly limit, and the limit of each department. Only an administrator account sets
 * limits (the server says so in `can_edit_config`); a leader sees their departments and may ask for more. Nothing for others. */
export function PersonQuotaPanel({ officeId }: { officeId?: string }) {
  const { t } = useT();
  const errText = useErrText();
  const { data, err, reload } = useLoad(() => personQuotaApi.people().catch(() => null));
  const [bad, setBad] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [def, setDef] = useState<string | null>(null);
  const [al, setAl] = useState<string | null>(null);
  // voice / typed control (the company-wide limits; saving is a confirmed action, never a fill)
  const hi = useAssistForm("budget-limits", {
    enabled: !!data?.can_edit_config && !officeId,
    values: {
      default_usd: def ?? (data && data.config.default_usd > 0 ? String(data.config.default_usd) : ""),
      alert_pcts: al ?? (data ? alertsText(data.config.alert_pcts) : ""),
    },
    set: { default_usd: setDef, alert_pcts: setAl },
    actions: { save: () => saveCfg() },
  });
  if (!data) return err ? <Notice kind="err">{err}</Notice> : null;
  const fail = (e: unknown) => { setMsg(null); setBad(errText(e)); };
  const done = () => { setBad(null); setMsg(t("adm.saved")); reload(); };
  const depts = officeId ? data.departments.filter((d) => d.office_id === officeId) : data.departments;
  const people = officeId ? data.people.filter((p) => p.office_id === officeId) : data.people;
  const dv = def ?? (data.config.default_usd > 0 ? String(data.config.default_usd) : "");
  const dp = parseAmount(dv);
  const av = al ?? alertsText(data.config.alert_pcts);
  const ap = parseAlerts(av);
  const saveCfg = async () => {
    if (!dp.ok) return;
    if (ap === null) return;
    try { await personQuotaApi.setConfig({ default_usd: dp.value ?? 0, alert_pcts: ap }); setDef(null); setAl(null); done(); } catch (e) { fail(e); }
  };
  const refreshNeeds = () => { void useNeedsYou.getState().loadCount(); };
  return (
    <Panel title={t("quota.title")} body={t(data.can_edit_config ? "quota.body.direction" : "quota.body.leader")}>
      {bad && <Notice kind="err">{bad}</Notice>}
      {msg && <Notice kind="ok">{msg}</Notice>}
      {data.can_edit_config && !officeId && (
        <div data-testid="quota-config" className="mb-3 flex flex-wrap items-end gap-3">
          <label className="text-[12px] text-ink2">{t("quota.default")}
            <input className={`${inputCls} mt-1 block w-36 ${hi("default_usd")}`} type="number" min={0} step="1" placeholder={t("quota.none")} value={dv} onChange={(e) => setDef(e.target.value)} /></label>
          <label className="text-[12px] text-ink2">{t("quota.alerts")}
            <input data-testid="quota-alerts" aria-invalid={ap === null} className={`${inputCls} mt-1 block w-36 ${ap === null ? "border-err" : ""} ${hi("alert_pcts")}`} placeholder="80, 100" value={av} onChange={(e) => setAl(e.target.value)} /></label>
          <Btn kind="primary" disabled={!dp.ok || ap === null || (def === null && al === null)} onClick={saveCfg}>{t("adm.spend.save")}</Btn>
        </div>
      )}
      {depts.length > 0 && (
        <div className="mb-3 overflow-x-auto rounded-lg border border-line wf-scroll-x">
          <table data-testid="quota-departments" className="w-full min-w-[560px] border-collapse">
            <thead className="bg-panel2"><tr>
              <th className={thCls}>{t("quota.dept")}</th><th className={thCls}>{t("quota.dept.limit")}</th>
              <th className={thCls}>{t(data.can_edit_config ? "quota.dept.own" : "quota.dept.more")}</th>
            </tr></thead>
            <tbody>{depts.map((d) => <DeptRow key={`${d.office_id}:${d.own_usd}:${d.asked}`} d={d} all={data.departments} canEdit={data.can_edit_config} onDone={() => { done(); refreshNeeds(); }} onError={fail} />)}</tbody>
          </table>
        </div>
      )}
      {people.length === 0 ? <p className="text-[12.5px] text-mute">{t("quota.noPeople")}</p> : (
        <div className="overflow-x-auto rounded-lg border border-line wf-scroll-x">
          <table data-testid="quota-people" className="w-full min-w-[640px] border-collapse">
            <thead className="bg-panel2"><tr>
              <th className={thCls}>{t("quota.person")}</th><th className={thCls}>{t("adm.spend.spent")}</th>
              <th className={thCls}>{t("quota.month")}</th><th className={thCls}>{t("quota.exception")}</th><th className={thCls} />
            </tr></thead>
            <tbody>{people.map((p) => <PersonRow key={`${p.user_id}:${p.base_usd}:${p.custom}`} p={p} onDone={() => { done(); refreshNeeds(); }} onError={fail} />)}</tbody>
          </table>
        </div>
      )}
      <p className="text-[11.5px] text-mute">{t("quota.note")}</p>
    </Panel>
  );
}

/** In "Te necesitan": an administrator answers a request for more: an extra for this month (an account) or the new monthly
 * limit of every account (a department). */
export function QuotaDecision({ id, scope, onAnswered, onError }: { id: string; scope: "account" | "department"; onAnswered: () => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const [extra, setExtra] = useState(scope === "department" ? "" : "5");
  const [busy, setBusy] = useState(false);
  const p = parseAmount(extra);
  const run = async (f: () => Promise<void>) => { setBusy(true); try { await f(); onAnswered(); } catch (e) { onError(e); } setBusy(false); };
  return (
    <div data-testid={`quota-decision-${id}`} className="flex flex-wrap items-end gap-2">
      <label className="text-[12px] text-ink2">{t(scope === "department" ? "quota.newLimit" : "quota.addUsd")}
        <input className={`${inputCls} mt-1 block w-24`} type="number" min={1} step="1" value={extra} onChange={(e) => setExtra(e.target.value)} /></label>
      <Btn kind="primary" disabled={busy || !p.ok || !p.value} data-testid={`quota-approve-${id}`} onClick={() => run(() => personQuotaApi.approve(id, scope, p.ok ? p.value ?? 0 : 0))}>{t(scope === "department" ? "quota.approveLimit" : "quota.approve")}</Btn>
      <Btn kind="ghost" disabled={busy} data-testid={`quota-deny-${id}`} onClick={() => run(() => personQuotaApi.deny(id))}>{t("quota.deny")}</Btn>
    </div>
  );
}
