"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { outcomesApi } from "@/lib/outcomesApi";
import {
  ALL_KIND, OUTCOME_RANGES, cycleDirection, fromHours, outcomesCsv, pctText, timeParts, toHours, visibleGroups,
  type OutcomeDept, type OutcomeGroup, type OutcomeMeasures, type OutcomeReport, type OutcomeTrend, type TimeParts,
} from "@/lib/outcomesLogic";
import { downloadText } from "@/lib/adoptionLogic";
import { Icon } from "../icons";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

/**
 * Resultados: the outcome of the work of each department, agent and kind of work (how long it takes, how much needs no
 * person, exceptions, rework, deadline), against the baseline the leader entered. Never "hours or money saved": without
 * a baseline only the trend against the previous period shows, and with few cases it says so. Server: GET /direction/outcomes.
 */
export function OutcomesPanel({ embedded = false }: { embedded?: boolean }) {
  const { t } = useT();
  const [days, setDays] = useState<number>(30);
  const [office, setOffice] = useState("");
  const [report, setReport] = useState<OutcomeReport | null>(null);
  const [options, setOptions] = useState<{ id: string; name: string }[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const seq = useRef(0);

  const load = useCallback(async () => {
    const mine = ++seq.current;
    try {
      const r = await outcomesApi.report(days, office);
      if (mine !== seq.current) return;
      setReport(r);
      setErr(null);
      if (!office) setOptions(r.departments.map((d) => ({ id: d.id, name: d.id === "general" ? t("offices.general") : d.name })));
    } catch (e) {
      if (mine === seq.current) setErr(e);
    }
  }, [days, office, t]);
  useEffect(() => { void load(); }, [load]);

  const depts = report?.departments ?? [];
  const exportCsv = () => downloadText(`${t("outcome.csv.file")}-${new Date().toISOString().slice(0, 10)}.csv`, outcomesCsv(depts.map((d) => ({ ...d, name: d.id === "general" ? t("offices.general") : d.name })), {
    scope: t("outcome.csv.scope"), department: t("outcome.csv.department"), name: t("outcome.csv.name"), cases: t("outcome.m.cases"), median: t("outcome.csv.median"), p90: t("outcome.csv.p90"),
    unattended: t("outcome.m.unattended"), exceptions: t("outcome.m.exceptions"), rework: t("outcome.m.rework"), onTime: t("outcome.m.onTime"), baseline: t("outcome.csv.baseline"),
    change: t("outcome.csv.change"), scopeDept: t("outcome.csv.scopeDept"), scopeAgent: t("outcome.csv.scopeAgent"), scopeKind: t("outcome.csv.scopeKind"), general: t("offices.general"), all: t("outcome.kind.all"),
  }, (d) => d.id === "general"));

  return (
    <div data-testid="outcomes-panel" className={embedded ? "space-y-3" : "mx-auto max-w-5xl space-y-3 px-4 py-4 sm:px-6"}>
      <div className="flex flex-wrap items-center gap-2">
        {options.length > 1 && (
          <label className="flex min-w-0 items-center gap-2 text-[12.5px] text-ink2">
            <span className="shrink-0">{t("outcome.filter.dept")}</span>
            <select data-testid="outcomes-office" value={office} onChange={(e) => setOffice(e.target.value)} className="min-h-9 min-w-0 rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink">
              <option value="">{t("outcome.filter.all")}</option>
              {options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          </label>
        )}
        <div role="group" aria-label={t("outcome.filter.range")} className="flex rounded-[10px] border border-line bg-panel p-0.5 text-[12.5px] font-medium">
          {OUTCOME_RANGES.map((n) => (
            <button key={n} type="button" data-testid={`outcomes-range-${n}`} aria-pressed={days === n} onClick={() => setDays(n)}
              className={`min-h-9 rounded-[8px] px-3 transition ${days === n ? "bg-accent text-white" : "text-ink2 hover:bg-panel2"}`}>{t("outcome.filter.days", { n })}</button>
          ))}
        </div>
        {depts.length > 0 && <div className="ml-auto"><Btn data-testid="outcomes-csv" onClick={exportCsv}>{t("outcome.csv.btn")}</Btn></div>}
      </div>
      <p className="text-[12.5px] text-mute">{t("outcome.note")}</p>
      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "outcome.err.load" }} />}
      {!report && err == null && <Loading rows={4} />}
      <ul className="grid gap-3" data-testid="outcomes-list">
        {depts.map((d) => <DeptCard key={d.id} d={d} minCases={report?.min_cases ?? 5} onChanged={() => void load()} />)}
      </ul>
    </div>
  );
}

function useTime() {
  const { t } = useT();
  return (h: number | null | undefined): string => {
    const p: TimeParts = timeParts(h);
    return p.unit === "none" ? "—" : t(`outcome.time.${p.unit}`, { n: String(p.n).replace(".", ",") });
  };
}

function DeptCard({ d, minCases, onChanged }: { d: OutcomeDept; minCases: number; onChanged: () => void }) {
  const { t } = useT();
  const title = d.id === "general" ? t("offices.general") : d.name;
  const agents = visibleGroups(d.agents);
  const kinds = visibleGroups(d.kinds);
  return (
    <li data-testid={`outcomes-card-${d.id}`} className="rounded-[10px] border border-line bg-panel p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="min-w-0 truncate text-[15px] font-semibold text-ink">{title}</h2>
        {d.counts_only && (
          <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2"><Icon name="lock" size={11} />{t("outcome.private")}</span>
        )}
      </div>
      <Measures m={d.measures} minCases={minCases} testid={`outcomes-measures-${d.id}`} />
      <Trend trend={d.trend} baseline={d.baseline != null} />
      {!d.counts_only && <BaselineBox office={d.id} kind={ALL_KIND} group={d} kindLabel={t("outcome.kind.all")} onChanged={onChanged} />}

      {kinds.length > 0 && (
        <GroupTable title={t("outcome.dept.kinds")} rows={kinds} testid={`outcomes-kinds-${d.id}`} kinds={{ office: d.id, onChanged }} />
      )}
      {agents.length > 0 && <GroupTable title={t("outcome.dept.agents")} rows={agents} testid={`outcomes-agents-${d.id}`} />}
      {!d.counts_only && d.measures.cases === 0 && <p className="mt-3 text-[12.5px] text-mute">{t("outcome.empty")}</p>}
    </li>
  );
}

function Measures({ m, minCases, testid }: { m: OutcomeMeasures; minCases: number; testid: string }) {
  const { t } = useT();
  const time = useTime();
  return (
    <div data-testid={testid} className="mt-3">
      <p className="text-[12.5px] text-ink2">{t("outcome.cases", { count: m.cases })}</p>
      {m.few ? (
        <p data-testid={`${testid}-few`} className="mt-1 rounded-[10px] bg-panel2 px-3 py-2 text-[13px] text-ink2">
          {t("outcome.few")} <span className="text-mute">{t("outcome.fewHint", { n: minCases })}</span>
        </p>
      ) : (
        <dl className="mt-1 grid grid-cols-2 gap-x-4 gap-y-2 text-[12.5px] sm:grid-cols-3 lg:grid-cols-6">
          <Stat label={t("outcome.m.median")} value={time(m.cycle_median_hours)} hint={t("outcome.help.cycle")} />
          <Stat label={t("outcome.m.p90")} value={time(m.cycle_p90_hours)} hint={t("outcome.help.p90")} />
          <Stat label={t("outcome.m.unattended")} value={pctText(m.unattended_pct)} hint={t("outcome.help.unattended")} />
          <Stat label={t("outcome.m.exceptions")} value={pctText(m.exception_pct)} hint={t("outcome.help.exceptions")} />
          <Stat label={t("outcome.m.rework")} value={pctText(m.rework_pct)} hint={t("outcome.help.rework")} />
          <Stat label={t("outcome.m.onTime")} value={m.on_time_pct == null ? "—" : pctText(m.on_time_pct)} hint={m.on_time_pct == null ? t("outcome.help.noDeadline") : t("outcome.help.onTime")} />
        </dl>
      )}
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="min-w-0" title={hint}>
      <dt className="truncate text-mute">{label}</dt>
      <dd className="font-semibold text-ink">{value}</dd>
    </div>
  );
}

/** The change against the previous period; shown with or without a baseline (without it, it is all there is). */
function Trend({ trend, baseline }: { trend: OutcomeTrend | null; baseline: boolean }) {
  const { t } = useT();
  const dir = cycleDirection(trend?.cycle_pct);
  const pts = (v: number | null | undefined) => (v == null ? "" : `${v > 0 ? "+" : ""}${String(v).replace(".", ",")}`);
  if (!trend) return baseline ? null : <p className="mt-2 text-[12.5px] text-mute" data-testid="outcomes-trend-none">{t("outcome.trend.none")}</p>;
  const parts: string[] = [];
  if (dir === "faster" || dir === "slower") parts.push(t(dir === "faster" ? "outcome.trend.faster" : "outcome.trend.slower", { n: String(Math.abs(trend.cycle_pct ?? 0)).replace(".", ",") }));
  else if (dir === "same") parts.push(t("outcome.trend.same"));
  if (trend.unattended_points != null) parts.push(t("outcome.trend.unattended", { n: pts(trend.unattended_points) }));
  if (trend.exception_points != null) parts.push(t("outcome.trend.exceptions", { n: pts(trend.exception_points) }));
  return <p className="mt-2 text-[12.5px] text-ink2" data-testid="outcomes-trend"><b className="text-ink">{t("outcome.trend.title")}:</b> {parts.join(" · ")}</p>;
}

/** The baseline of a kind of work: what the leader says it was before the agents, next to what is measured now. */
function BaselineBox({ office, kind, group, kindLabel, onChanged }: { office: string; kind: string; group: OutcomeGroup; kindLabel: string; onChanged: () => void }) {
  const { t } = useT();
  const time = useTime();
  const b = group.baseline;
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [unit, setUnit] = useState<"hours" | "days">("days");
  const [target, setTarget] = useState("");
  const [targetUnit, setTargetUnit] = useState<"hours" | "days">("days");
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const start = () => {
    const f = b ? fromHours(b.baseline_hours) : { value: "", unit: "days" as const };
    const tg = b?.target_hours ? fromHours(b.target_hours) : { value: "", unit: "days" as const };
    setValue(f.value); setUnit(f.unit); setTarget(tg.value); setTargetUnit(tg.unit); setNote(b?.note ?? ""); setProblem(null); setErr(null); setOpen(true);
  };
  const save = async () => {
    const hours = toHours(value, unit);
    if (hours == null) { setProblem(t("outcome.base.invalid")); return; }
    const tgt = target.trim() ? toHours(target, targetUnit) : null;
    if (target.trim() && tgt == null) { setProblem(t("outcome.base.invalid")); return; }
    setBusy(true); setProblem(null);
    try { await outcomesApi.saveBaseline({ office, kind, baseline_hours: hours, target_hours: tgt, note: note.trim() }); setOpen(false); onChanged(); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const remove = async () => {
    setBusy(true);
    try { await outcomesApi.removeBaseline(office, kind); setOpen(false); onChanged(); } catch (e) { setErr(e); } finally { setBusy(false); }
  };

  const change = b?.change_pct;
  return (
    <div data-testid={`outcomes-baseline-${office}-${kind}`} className="mt-3 rounded-[10px] border border-line bg-panel2/50 p-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 className="text-[12.5px] font-semibold text-ink2">{t("outcome.base.title")} · {kindLabel}</h3>
        {!open && <button type="button" data-testid={`outcomes-baseline-edit-${office}-${kind}`} onClick={start} className="text-[12px] font-medium text-accent hover:underline">{t(b ? "outcome.base.edit" : "outcome.base.set")}</button>}
      </div>
      {!open && (b ? (
        <p className="mt-1 text-[13px] text-ink">
          {t("outcome.base.before", { time: time(b.baseline_hours) })} · {t("outcome.base.now", { time: time(group.measures.cycle_median_hours) })}
          {change != null && Math.abs(change) >= 1 && <> · <b>{t(change < 0 ? "outcome.base.faster" : "outcome.base.slower", { n: String(Math.abs(change)).replace(".", ",") })}</b></>}
          {b.target_hours != null && <span className="text-mute">{" · "}{t("outcome.base.target", { time: time(b.target_hours) })}</span>}
          {b.note && <span className="block text-[12px] text-mute">{b.note}</span>}
        </p>
      ) : <p className="mt-1 text-[12.5px] text-mute">{t("outcome.base.none")}</p>)}
      {open && (
        <div className="mt-2 space-y-2 text-[13px]">
          <label className="flex flex-wrap items-center gap-2 text-ink2">
            <span>{t("outcome.base.form.value")}</span>
            <input data-testid="outcomes-baseline-value" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} className="min-h-9 w-24 rounded-[10px] border border-line bg-panel px-2 text-ink" />
            <UnitSelect value={unit} onChange={setUnit} />
          </label>
          <label className="flex flex-wrap items-center gap-2 text-ink2">
            <span>{t("outcome.base.form.target")}</span>
            <input data-testid="outcomes-baseline-target" inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} className="min-h-9 w-24 rounded-[10px] border border-line bg-panel px-2 text-ink" />
            <UnitSelect value={targetUnit} onChange={setTargetUnit} />
          </label>
          <label className="block text-ink2">
            <span>{t("outcome.base.form.note")}</span>
            <input data-testid="outcomes-baseline-note" maxLength={200} value={note} placeholder={t("outcome.base.form.placeholder")} onChange={(e) => setNote(e.target.value)} className="mt-1 min-h-9 w-full rounded-[10px] border border-line bg-panel px-2 text-ink" />
          </label>
          {problem && <p role="alert" className="text-[12.5px] text-err">{problem}</p>}
          {err != null && <ErrorNote err={err} context={{ fallbackKey: "outcome.err.save" }} />}
          <div className="flex flex-wrap gap-2">
            <Btn kind="primary" disabled={busy} data-testid="outcomes-baseline-save" onClick={() => void save()}>{t("outcome.base.save")}</Btn>
            <Btn disabled={busy} onClick={() => setOpen(false)}>{t("outcome.cancel")}</Btn>
            {b && <Btn disabled={busy} onClick={() => void remove()}>{t("outcome.base.remove")}</Btn>}
          </div>
        </div>
      )}
    </div>
  );
}

function UnitSelect({ value, onChange }: { value: "hours" | "days"; onChange: (v: "hours" | "days") => void }) {
  const { t } = useT();
  return (
    <select value={value} onChange={(e) => onChange(e.target.value as "hours" | "days")} className="min-h-9 rounded-[10px] border border-line bg-panel px-2 text-ink">
      <option value="hours">{t("outcome.unit.hours")}</option>
      <option value="days">{t("outcome.unit.days")}</option>
    </select>
  );
}

function GroupTable({ title, rows, testid, kinds }: { title: string; rows: OutcomeGroup[]; testid: string; kinds?: { office: string; onChanged: () => void } }) {
  const { t } = useT();
  const time = useTime();
  const [editing, setEditing] = useState<string | null>(null);
  return (
    <div className="mt-4">
      <h3 className="text-[12.5px] font-semibold text-ink2">{title}</h3>
      <div className="mt-1 overflow-x-auto">
        <table data-testid={testid} className="w-full min-w-[560px] border-collapse text-left text-[12.5px]">
          <thead>
            <tr className="border-b border-line text-mute">
              <th scope="col" className="py-1.5 pr-3 font-medium">{t("outcome.col.name")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("outcome.m.cases")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("outcome.m.median")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("outcome.m.unattended")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("outcome.m.exceptions")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("outcome.m.rework")}</th>
              <th scope="col" className="py-1.5 pl-2 text-right font-medium">{kinds ? t("outcome.col.baseline") : t("outcome.m.onTime")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((g) => (
              <RowFragment key={g.id} g={g} few={g.measures.few} time={time} kinds={kinds} editing={editing === g.id} setEditing={(v) => setEditing(v ? g.id : null)} />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function RowFragment({ g, few, time, kinds, editing, setEditing }: {
  g: OutcomeGroup; few: boolean; time: (h: number | null | undefined) => string; kinds?: { office: string; onChanged: () => void }; editing: boolean; setEditing: (v: boolean) => void;
}) {
  const { t } = useT();
  const m = g.measures;
  const base = g.baseline;
  return (
    <>
      <tr className="border-b border-line/60 text-ink">
        <th scope="row" className="py-1.5 pr-3 font-normal text-ink2">{g.name || g.id}</th>
        <td className="px-2 py-1.5 text-right">{m.cases}</td>
        {few ? <td colSpan={4} className="px-2 py-1.5 text-right text-mute">{t("outcome.few")}</td> : (
          <>
            <td className="px-2 py-1.5 text-right">{time(m.cycle_median_hours)}</td>
            <td className="px-2 py-1.5 text-right">{pctText(m.unattended_pct)}</td>
            <td className="px-2 py-1.5 text-right">{pctText(m.exception_pct)}</td>
            <td className="px-2 py-1.5 text-right">{pctText(m.rework_pct)}</td>
          </>
        )}
        <td className="py-1.5 pl-2 text-right">
          {kinds ? (
            <button type="button" data-testid={`outcomes-kind-edit-${g.id}`} onClick={() => setEditing(!editing)} className="text-accent hover:underline">
              {base ? `${time(base.baseline_hours)}${base.change_pct != null && Math.abs(base.change_pct) >= 1 ? ` (${base.change_pct > 0 ? "+" : ""}${String(base.change_pct).replace(".", ",")} %)` : ""}` : t("outcome.base.set")}
            </button>
          ) : (m.on_time_pct == null ? "—" : pctText(m.on_time_pct))}
        </td>
      </tr>
      {kinds && editing && (
        <tr><td colSpan={7} className="pb-2">
          <BaselineBox office={kinds.office} kind={g.id} group={g} kindLabel={g.name || g.id} onChanged={() => { setEditing(false); kinds.onChanged(); }} />
        </td></tr>
      )}
    </>
  );
}
