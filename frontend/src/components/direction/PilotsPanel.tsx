"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import { pilotsApi, type EndPlan, type Pilot, type PilotDetail } from "@/lib/pilotsApi";
import { DATA_HANDLINGS, PILOT_METRICS, endKey, endProblem, decisionsFor, defaultDirection, daysKey, emptyCriterion, emptyPilot, extendProblem, isPct, needsDecision, pilotProblem, progressPct, statusTone, targetText, type PilotDraft } from "@/lib/pilotsLogic";
import { deptStartApi } from "@/lib/deptStartApi";
import { criteriaToDraft } from "@/lib/deptStartLogic";
import { Btn } from "../ui";
import { gov, type Member } from "../admin/governanceApi";
import { Field, inputCls, Notice, Panel, useErrText, useLoad, when } from "../admin/AdminParts";

const today = () => new Date().toISOString().slice(0, 10);
type Msg = { kind: "ok" | "err"; text: string } | null;

/** Pilots of the company: the list, the dashboard against the success criteria, and the decision (extend, convert or end). */
export function PilotsPanel({ focus = "" }: { focus?: string }) {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => pilotsApi.list());
  const [open, setOpen] = useState<string | null>(focus || null);
  const [creating, setCreating] = useState(false);
  if (!data && !err) return null;
  if (data && data.pilots.length === 0 && !data.can_create) return null;
  return (
    <Panel title={t("pilot.title")} help="pilot" body={t("pilot.body")} testid="dir-pilots">
      {err && <Notice kind="err">{err}</Notice>}
      {data && !data.gate_enforced && <Notice kind="warn">{t("pilot.gateOff")}</Notice>}
      {data?.pilots.length === 0 && <p className="text-[12.5px] text-mute">{t("pilot.none")}</p>}
      <ul className="space-y-2">
        {(data?.pilots ?? []).map((p) => (
          <li key={p.id} className="rounded-lg border border-line bg-panel2/40 p-3">
            <button type="button" className="flex w-full items-center justify-between gap-3 text-left" onClick={() => setOpen(open === p.id ? null : p.id)} data-testid={`pilot-row-${p.id}`}>
              <span><b className="text-[13px] text-ink">{p.name}</b> <span className="text-[12px] text-mute">· {t(`pilot.phase.${p.phase}`)}</span></span>
              <span className={`text-[12px] ${needsDecision(p) ? "font-semibold text-warn" : "text-mute"}`}>{p.status === "open" ? <Days left={p.days_left} /> : when(p.decision_date, "es")}</span>
            </button>
            {open === p.id && <PilotDetailView id={p.id} onChange={reload} />}
          </li>
        ))}
      </ul>
      {data?.can_create && (creating ? <PilotForm onDone={() => { setCreating(false); reload(); }} onCancel={() => setCreating(false)} /> : <div><Btn kind="primary" onClick={() => setCreating(true)} data-testid="pilot-new">{t("pilot.new")}</Btn></div>)}
    </Panel>
  );
}

function Days({ left }: { left: number }) {
  const { t } = useT();
  const d = daysKey(left);
  return <>{t(d.key, { n: d.n })}</>;
}

function PilotDetailView({ id, onChange }: { id: string; onChange: () => void }) {
  const { t } = useT();
  const errText = useErrText();
  const { data, err, reload } = useLoad(() => pilotsApi.get(id));
  const [msg, setMsg] = useState<Msg>(null);
  const [decision, setDecision] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [nextDate, setNextDate] = useState("");
  const [vals, setVals] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<EndPlan | null>(null);
  const [typed, setTyped] = useState("");
  const choose = (o: string) => { setDecision(o); setPlan(null); setTyped(""); if (o === "end") void pilotsApi.endPreview(id).then(setPlan).catch(() => setPlan(null)); };
  if (err) return <Notice kind="err">{err}</Notice>;
  if (!data) return null;
  const { pilot: p, dashboard: d } = data;
  const guard = async (fn: () => Promise<void>) => { setMsg(null); try { await fn(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); } };
  const decide = () => guard(async () => {
    if (decision === "extend") { const pr = extendProblem(p.decision_date, nextDate, today()); if (pr) { setMsg({ kind: "err", text: t(pr) }); return; } }
    if (decision === "end") { const pr = endProblem(plan, typed); if (pr) { setMsg({ kind: "err", text: t(pr) }); return; } }
    if (!window.confirm(t(`pilot.confirm.${decision}`))) return;
    await pilotsApi.decide(id, decision!, note, nextDate, decision === "end" && plan?.deletes ? typed : "");
    setDecision(null); setNote(""); setMsg({ kind: "ok", text: t("pilot.decided") }); reload(); onChange();
  });
  const saveManual = (cid: string) => guard(async () => {
    const v = Number(vals[cid]);
    if (!(v >= 0) || vals[cid] === "") { setMsg({ kind: "err", text: t("pilot.err.value") }); return; }
    await pilotsApi.manual(id, cid, v, ""); setMsg({ kind: "ok", text: t("adm.saved") }); reload();
  });
  const options = decisionsFor({ can_decide: data.can_decide, can_convert: data.can_convert, extensions: p.extensions });
  return (
    <div className="mt-3 space-y-3" data-testid="pilot-detail">
      <p className="text-[12.5px] text-mute">{t("pilot.sponsor")}: <b className="text-ink">{p.sponsor_name}</b> · {p.start_date} → {p.decision_date}
        {p.budget_usd > 0 && <> · {t("pilot.budget")}: <b className="text-ink">{p.budget_usd} USD</b></>}</p>
      <div className="grid gap-2 sm:grid-cols-3">
        <Stat label={t("pilot.stat.people")} value={`${d.active_people}/${d.named_total}`} />
        <Stat label={t("pilot.stat.cases")} value={String(d.cases)} />
        <Stat label={t("pilot.stat.spend")} value={`${d.spend_usd.toFixed(2)} USD${d.spend_pct !== null ? ` (${Math.round(d.spend_pct)}%)` : ""}`} />
      </div>
      <table className="w-full text-left">
        <thead><tr><th className="px-2 py-1 text-[11px] font-semibold uppercase text-mute">{t("pilot.crit")}</th><th className="px-2 py-1 text-[11px] font-semibold uppercase text-mute">{t("pilot.goal")}</th><th className="px-2 py-1 text-[11px] font-semibold uppercase text-mute">{t("pilot.now")}</th><th className="px-2 py-1" /></tr></thead>
        <tbody>
          {d.criteria.map((c) => (
            <tr key={c.id} className="border-t border-line" data-testid={`pilot-crit-${c.metric}`}>
              <td className="px-2 py-1.5 text-[12.5px] text-ink">{c.name}</td>
              <td className="px-2 py-1.5 text-[12.5px] text-mute">{targetText(c, t("pilot.atLeast"), t("pilot.atMost"))}</td>
              <td className="px-2 py-1.5 text-[12.5px]">
                {c.metric === "manual" && data.can_edit && p.status === "open" ? (
                  <span className="flex items-center gap-1"><input className={`${inputCls} w-20`} type="number" min={0} value={vals[c.id] ?? (c.value ?? "")} onChange={(e) => setVals({ ...vals, [c.id]: e.target.value })} /><Btn onClick={() => saveManual(c.id)}>{t("adm.ret.save")}</Btn></span>
                ) : (
                  <span className={statusTone(c.status)}>{c.value === null ? t("pilot.noData") : `${Math.round(c.value * 10) / 10}${isPct(c.metric) ? "%" : ""}`}{c.few ? ` · ${t("pilot.few")}` : ""}</span>
                )}
              </td>
              <td className="w-28 px-2 py-1.5"><div className="h-1.5 rounded bg-line"><div className={`h-1.5 rounded ${c.status === "met" ? "bg-ok" : "bg-accent"}`} style={{ width: `${progressPct(c.value, c)}%` }} /></div></td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-[12.5px] text-ink" data-testid="pilot-reco">{t(`pilot.reco.${d.recommendation}`, { met: d.met, total: d.criteria.length })}</p>
      {p.status === "open" && options.length > 0 && (
        <div className="space-y-2 rounded-lg border border-line p-3">
          <div className="flex flex-wrap gap-2">
            {options.map((o) => <Btn key={o} kind={o === "end" ? "danger" : o === "convert" ? "primary" : "ghost"} onClick={() => choose(o)} data-testid={`pilot-decide-${o}`}>{t(`pilot.do.${o}`)}</Btn>)}
          </div>
          {decision && (
            <div className="space-y-2">
              {decision === "extend" && <Field label={t("pilot.newDate")}><input className={inputCls} type="date" value={nextDate} onChange={(e) => setNextDate(e.target.value)} /></Field>}
              {decision === "end" && <EndPlanView plan={plan} handling={p.data_handling} days={p.keep_days} typed={typed} setTyped={setTyped} />}
              <Field label={t("pilot.note")}><input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
              <div className="flex gap-2"><Btn kind="primary" onClick={decide} data-testid="pilot-confirm">{t("pilot.confirmBtn")}</Btn><Btn onClick={() => setDecision(null)}>{t("pilot.cancel")}</Btn></div>
            </div>
          )}
        </div>
      )}
      {p.decisions.length > 0 && <ul className="space-y-0.5 text-[12px] text-mute">{p.decisions.map((x, i) => <li key={i}>{t(`pilot.do.${x.outcome}`)} · {when(x.at, "es")}{x.note ? ` · ${x.note}` : ""}{x.data ? ` · ${t(endKey(x.data), { date: when(x.data.delete_at, "es") })}` : ""}</li>)}</ul>}
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </div>
  );
}

/** What ending would do with the data, from the contract: the preview that nothing executes. */
function EndPlanView({ plan, handling, days, typed, setTyped }: { plan: EndPlan | null; handling: string; days: number; typed: string; setTyped: (v: string) => void }) {
  const { t } = useT();
  return (
    <div className="space-y-1 rounded-md border border-line bg-panel2/50 p-2 text-[12px] text-ink2" data-testid="pilot-end-plan">
      <p>{t(`pilot.data.${handling}`, { days })}</p>
      {plan?.deletes && plan.blockers.length > 0 && (
        <div className="text-warn" data-testid="pilot-end-blockers"><p>{t("pilot.end.blockedIntro")}</p><ul className="list-disc pl-5">{plan.blockers.map((b) => <li key={b}>{t(`pilot.end.block.${b}`)}</li>)}</ul></div>
      )}
      {plan?.deletes && plan.blockers.length === 0 && (
        <Field label={t("pilot.end.typeName")} hint={t("pilot.end.ownerOnly")}><input className={inputCls} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" data-testid="pilot-end-name" /></Field>
      )}
      {plan === null || (plan.deletes && plan.blockers.length > 0) ? null : !plan.available ? <p>{t("pilot.end.unavailable")}</p> : plan.held ? <p className="text-warn">{t("pilot.end.held")}</p>
        : plan.already_pending ? <p>{t("pilot.end.pending", { date: when(plan.delete_at, "es") })}</p> : <p>{t("pilot.end.willDelete", { date: when(plan.delete_at, "es") })}</p>}
      {plan?.available && plan.export && !plan.held && <p>{t("pilot.end.export")}</p>}
      {plan?.available && <p className="text-mute">{t("pilot.end.cancel")}</p>}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return <div className="rounded-lg border border-line bg-panel p-2.5"><div className="text-[11px] text-mute">{label}</div><div className="text-[14px] font-semibold text-ink">{value}</div></div>;
}

function PilotForm({ onDone, onCancel }: { onDone: () => void; onCancel: () => void }) {
  const { t } = useT();
  const errText = useErrText();
  const [d, setD] = useState<PilotDraft>(emptyPilot());
  const [people, setPeople] = useState<Member[]>([]);
  const [depts, setDepts] = useState<{ id: string; name: string }[]>([]);
  const [msg, setMsg] = useState<Msg>(null);
  useEffect(() => {
    let live = true;
    gov.members().then((r) => live && setPeople(r.members)).catch(() => undefined);
    officesApi.list().then((r) => live && setDepts(r.departments)).catch(() => undefined);
    return () => { live = false; };
  }, []);
  const toggle = (k: "offices" | "participants", v: string) => setD({ ...d, [k]: d[k].includes(v) ? d[k].filter((x) => x !== v) : [...d[k], v] });
  const setCrit = (i: number, patch: Partial<PilotDraft["criteria"][number]>) => setD({ ...d, criteria: d.criteria.map((c, j) => (j === i ? { ...c, ...patch } : c)) });
  // the success criteria usual for the type of the chosen departments (editable afterwards)
  const loadDefaults = async () => {
    try {
      const drafts = criteriaToDraft(await deptStartApi.defaults(d.offices), d.offices);
      if (drafts.length === 0) { setMsg({ kind: "err", text: t("pilot.f.defaults.none") }); return; }
      setD({ ...d, criteria: drafts.map((c) => ({ ...c, metric: c.metric as PilotDraft["criteria"][number]["metric"] })) });
      setMsg(null);
    } catch (e) { setMsg({ kind: "err", text: errText(e) }); }
  };
  const save = async () => {
    const p = pilotProblem(d, today());
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    try {
      await pilotsApi.create({ name: d.name.trim(), sponsor_id: d.sponsor_id, start_date: d.start_date, decision_date: d.decision_date, budget_usd: Number(d.budget_usd) || 0, offices: d.offices,
        participants: d.participants, criteria: d.criteria.map((c) => ({ name: c.name.trim(), metric: c.metric, direction: c.direction, target: Number(c.target) })), data_handling: d.data_handling });
      onDone();
    } catch (e) { setMsg({ kind: "err", text: errText(e) }); }
  };
  return (
    <div className="space-y-3 rounded-lg border border-line p-3" data-testid="pilot-form">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("pilot.f.name")}><input className={inputCls} value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} /></Field>
        <Field label={t("pilot.f.sponsor")}><select className={inputCls} value={d.sponsor_id} onChange={(e) => setD({ ...d, sponsor_id: e.target.value })}><option value="" />{people.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}</select></Field>
        <Field label={t("pilot.f.start")}><input className={inputCls} type="date" value={d.start_date} onChange={(e) => setD({ ...d, start_date: e.target.value })} /></Field>
        <Field label={t("pilot.f.decision")}><input className={inputCls} type="date" value={d.decision_date} onChange={(e) => setD({ ...d, decision_date: e.target.value })} /></Field>
        <Field label={t("pilot.f.budget")}><input className={inputCls} type="number" min={0} value={d.budget_usd} onChange={(e) => setD({ ...d, budget_usd: e.target.value })} /></Field>
        <Field label={t("pilot.f.data")}><select className={inputCls} value={d.data_handling} onChange={(e) => setD({ ...d, data_handling: e.target.value })}>{DATA_HANDLINGS.map((o) => <option key={o} value={o}>{t(`pilot.dh.${o}`)}</option>)}</select></Field>
      </div>
      <Field label={t("pilot.f.offices")}><div className="flex flex-wrap gap-2">{depts.map((o) => <label key={o.id} className="flex items-center gap-1 text-[12.5px]"><input type="checkbox" checked={d.offices.includes(o.id)} onChange={() => toggle("offices", o.id)} />{o.name}</label>)}</div></Field>
      <Field label={t("pilot.f.people")} hint={t("pilot.f.peopleHint")}><div className="flex max-h-32 flex-wrap gap-2 overflow-y-auto">{people.map((m) => <label key={m.user_id} className="flex items-center gap-1 text-[12.5px]"><input type="checkbox" checked={d.participants.includes(m.user_id)} onChange={() => toggle("participants", m.user_id)} />{m.name || m.email}</label>)}</div></Field>
      <div className="space-y-2">
        <b className="text-[12.5px] text-ink">{t("pilot.f.criteria")}</b>
        {d.criteria.map((c, i) => (
          <div key={i} className="grid gap-2 sm:grid-cols-[1fr_1fr_auto_6rem_auto]">
            <input className={inputCls} placeholder={t("pilot.f.critName")} value={c.name} onChange={(e) => setCrit(i, { name: e.target.value })} />
            <select className={inputCls} value={c.metric} onChange={(e) => setCrit(i, { metric: e.target.value as typeof c.metric, direction: defaultDirection(e.target.value as typeof c.metric) })}>{PILOT_METRICS.map((m) => <option key={m} value={m}>{t(`pilot.metric.${m}`)}</option>)}</select>
            <select className={inputCls} value={c.direction} disabled={c.metric !== "manual"} onChange={(e) => setCrit(i, { direction: e.target.value as "gte" | "lte" })}><option value="gte">{t("pilot.atLeast")}</option><option value="lte">{t("pilot.atMost")}</option></select>
            <input className={inputCls} type="number" min={0} value={c.target} onChange={(e) => setCrit(i, { target: e.target.value })} />
            <Btn onClick={() => setD({ ...d, criteria: d.criteria.filter((_, j) => j !== i) })}>×</Btn>
          </div>
        ))}
        {d.criteria.length < 8 && <Btn onClick={() => setD({ ...d, criteria: [...d.criteria, emptyCriterion()] })}>{t("pilot.f.addCrit")}</Btn>}
        {d.offices.length > 0 && <Btn onClick={loadDefaults} data-testid="pilot-defaults">{t("pilot.f.defaults")}</Btn>}
      </div>
      <div className="flex gap-2"><Btn kind="primary" onClick={save} data-testid="pilot-create">{t("pilot.f.create")}</Btn><Btn onClick={onCancel}>{t("pilot.cancel")}</Btn></div>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </div>
  );
}

export type { Pilot, PilotDetail };
