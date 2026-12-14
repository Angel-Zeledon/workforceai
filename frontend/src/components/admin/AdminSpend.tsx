"use client";
import { Fragment, useState } from "react";
import { useT } from "@/lib/i18n";
import { agentShare, barWidth, deptStatus, parseBudget } from "@/lib/departmentBudgetLogic";
import { Btn } from "../ui";
import { gov, type AgentSpend, type DepartmentSpend } from "./governanceApi";
import { PersonQuotaPanel } from "./AdminQuota";
import { showArea } from "@/lib/functionsLogic";
import { useMyFunctions } from "@/lib/useMyFunctions";
import { CapModeSelect, PeriodNote, PeriodSettings, useCaps } from "./BudgetCapsParts";
import type { CapsInfo } from "@/lib/budgetCapsLogic";
import { inputCls, Notice, Panel, tdCls, thCls, useErrText, useLoad, usd } from "./AdminParts";

const STATUS_TONE = { no_limit: "text-mute", ok: "text-ok", warning: "text-warn font-semibold", over: "text-err font-semibold" } as const;

/** One agent of a department: its spend and, for the direction, its own monthly cap. */
function AgentLine({ a, share, editable, onDone, onError }: { a: AgentSpend; share: number; editable: boolean; onDone: () => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const [cap, setCap] = useState(a.cap_usd > 0 ? String(a.cap_usd) : "");
  const next = parseBudget(cap);
  const dirty = next !== null && next !== a.cap_usd;
  const save = async () => {
    if (next === null) return;
    try { await gov.setAgentCap(a.id, next); onDone(); } catch (e) { onError(e); }
  };
  return (
    <tr data-testid="adm-agent-row" className="border-t border-line">
      <td className={tdCls}><b>{a.name}</b><span className="block text-[11px] text-mute">{a.role}</span></td>
      <td className={`${tdCls} whitespace-nowrap`}>{usd(a.month_spend_usd)}</td>
      <td className={`${tdCls} whitespace-nowrap`}>{share}%</td>
      {editable && (
        <>
          <td className={tdCls}><input aria-label={t("adm.spend.agentCap")} className={inputCls} type="number" min={0} step="0.5" placeholder={t("adm.spend.noCap")} value={cap} onChange={(e) => setCap(e.target.value)} /></td>
          <td className={tdCls}><Btn kind="primary" disabled={!dirty} onClick={save}>{t("adm.spend.save")}</Btn></td>
        </>
      )}
    </tr>
  );
}

/** The table of departments: spend of the month, budget, % used and state, with the breakdown by agent. */
export function DepartmentBudgetTable({ departments, editable, caps, onModeChanged, onSaveLimit, onChanged, onError }: {
  departments: DepartmentSpend[]; editable: boolean; caps?: CapsInfo; onModeChanged?: () => void;
  onSaveLimit?: (id: string, usd: number) => Promise<void>; onChanged?: () => void; onError?: (e: unknown) => void;
}) {
  const { t } = useT();
  const [open, setOpen] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const bad = (e: unknown) => onError?.(e);
  return (
    <div className="overflow-x-auto rounded-lg border border-line wf-scroll-x">
      <table data-testid="adm-depts" className="w-full min-w-[720px] border-collapse">
        <thead className="bg-panel2"><tr>
          <th className={thCls}>{t("adm.spend.department")}</th><th className={thCls}>{t("adm.spend.spent")}</th>
          <th className={thCls}>{caps ? t("capmode.limitHeader") : t("adm.spend.limit")}</th><th className={thCls}>{t("adm.spend.pct")}</th>
          <th className={thCls}>{t("adm.spend.state")}</th>
          {caps && <th className={thCls}>{t("capmode.atCap")}</th>}
          {editable && <th className={thCls} />}
        </tr></thead>
        <tbody>
          {departments.map((d) => {
            const status = deptStatus(d);
            const value = draft[d.id] ?? (d.limit_usd > 0 ? String(d.limit_usd) : "");
            const next = parseBudget(value);
            const dirty = next !== null && next !== d.limit_usd;
            const isOpen = open === d.id;
            return (
              <Fragment key={d.id}>
                <tr data-testid="adm-dept" data-status={status} className="border-t border-line align-top">
                  <td className={tdCls}>
                    <button type="button" aria-expanded={isOpen} data-testid="adm-dept-toggle" onClick={() => setOpen(isOpen ? null : d.id)} className="text-left font-semibold text-ink hover:text-accent">
                      <span aria-hidden className="mr-1 inline-block w-3 text-mute">{isOpen ? "▾" : "▸"}</span>{d.name}
                    </button>
                    <span className="block pl-4 text-[11px] text-mute">{t("adm.spend.agentsN", { count: d.agents })}</span>
                  </td>
                  <td className={`${tdCls} whitespace-nowrap`}>{usd(d.month_spend_usd)}</td>
                  <td className={tdCls}>
                    {editable ? (
                      <input aria-label={t("adm.spend.limitOf", { name: d.name })} className={inputCls} type="number" min={0} step="1" placeholder={t("adm.spend.noCap")} value={value} onChange={(e) => setDraft({ ...draft, [d.id]: e.target.value })} />
                    ) : d.limit_usd > 0 ? usd(d.limit_usd) : <span className="text-mute">{t("adm.spend.noCap")}</span>}
                  </td>
                  <td className={tdCls}>
                    {d.limit_usd > 0 ? (
                      <div className="w-28">
                        <span className="text-[12px]">{d.used_pct}%</span>
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-line" aria-hidden><div className={`h-full ${status === "over" ? "bg-err" : status === "warning" ? "bg-warn" : "bg-accent"}`} style={{ width: `${barWidth(d)}%` }} /></div>
                      </div>
                    ) : <span className="text-mute">—</span>}
                  </td>
                  <td className={`${tdCls} ${STATUS_TONE[status]}`}>{t(`adm.spend.status.${status}`)}</td>
                  {caps && <td className={tdCls}>{d.limit_usd > 0 ? <CapModeSelect caps={caps} scope="department" id={d.id} officeId={d.id} onChanged={onModeChanged} onError={bad} /> : <span className="text-mute">—</span>}</td>}
                  {editable && (
                    <td className={tdCls}>
                      <Btn kind="primary" disabled={!dirty} onClick={async () => {
                        if (next === null || !onSaveLimit) return;
                        try { await onSaveLimit(d.id, next); setDraft((x) => { const { [d.id]: _gone, ...rest } = x; return rest; }); } catch (e) { bad(e); }
                      }}>{t("adm.spend.save")}</Btn>
                    </td>
                  )}
                </tr>
                {isOpen && (
                  <tr data-testid="adm-dept-detail" className="border-t border-line bg-panel2/40">
                    <td colSpan={(editable ? 6 : 5) + (caps ? 1 : 0)} className="px-3 py-2">
                      {d.members.length === 0 ? <p className="text-[12px] text-mute">{t("adm.spend.noAgents")}</p> : (
                        <table className="w-full border-collapse">
                          <thead><tr>
                            <th className={thCls}>{t("adm.spend.agent")}</th><th className={thCls}>{t("adm.spend.spent")}</th><th className={thCls}>{t("adm.spend.share")}</th>
                            {editable && <><th className={thCls}>{t("adm.spend.agentCap")}</th><th className={thCls} /></>}
                          </tr></thead>
                          <tbody>{d.members.map((a) => <AgentLine key={`${a.id}:${a.cap_usd}`} a={a} share={agentShare(a.month_spend_usd, d.month_spend_usd)} editable={editable} onDone={() => onChanged?.()} onError={bad} />)}</tbody>
                        </table>
                      )}
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Spend of the month by department (real offices) with the monthly budget of each and the breakdown by agent. */
export function AdminSpend() {
  const { t } = useT();
  const errText = useErrText();
  const { data, err, reload } = useLoad(() => gov.overview());
  const [msg, setMsg] = useState<string | null>(null);
  const [bad, setBad] = useState<string | null>(null);
  const fail = (e: unknown) => { setMsg(null); setBad(errText(e)); };
  const done = () => { setBad(null); setMsg(t("adm.saved")); reload(); };
  const { caps, reload: reloadCaps } = useCaps();
  const held = useMyFunctions();
  const saveLimit = async (id: string, value: number) => { await gov.setDepartmentLimit(id, value); done(); };
  return (
    <div className="space-y-5" data-testid="adm-spend">
      {(err || bad) && <Notice kind="err">{err || bad}</Notice>}
      {msg && <Notice kind="ok">{msg}</Notice>}
      <Panel title={t("adm.spend.deptTitle")} body={t("adm.spend.body")}>
        <PeriodSettings caps={caps} onSaved={() => { reloadCaps(); reload(); }} />
        <p className="mb-2 text-[12px] text-ink2"><PeriodNote caps={caps} /></p>
        <DepartmentBudgetTable departments={data?.departments ?? []} editable={showArea(held, "billing")} caps={caps} onModeChanged={() => { setBad(null); reloadCaps(); }} onSaveLimit={saveLimit} onChanged={done} onError={fail} />
        <p className="text-[11.5px] text-mute">{t("capmode.enforceNote")}</p>
      </Panel>
      <PersonQuotaPanel />
    </div>
  );
}

/** The leader's view: the budget of their office, read only. Renders nothing for anybody who does not lead one. */
export function OfficeBudget({ officeId }: { officeId: string }) {
  const { t } = useT();
  const { data } = useLoad(() => gov.myDepartments().catch(() => null));
  const { caps, reload: reloadCaps } = useCaps();
  const mine = data?.departments.filter((d) => d.id === officeId) ?? [];
  if (mine.length === 0) return null;
  return (
    <section data-testid="office-budget" className="mb-4 rounded-xl border border-line bg-panel p-4">
      <h2 className="text-[14px] font-semibold text-ink">{t("adm.spend.officeTitle")}</h2>
      <p className="mb-3 mt-1 text-[12.5px] text-mute">{t("adm.spend.officeBody")}</p>
      <p className="mb-2 text-[12px] text-ink2"><PeriodNote caps={caps} /></p>
      <DepartmentBudgetTable departments={mine} editable={false} caps={caps} onModeChanged={reloadCaps} />
      <div className="mt-4"><PersonQuotaPanel officeId={officeId} /></div>
    </section>
  );
}
