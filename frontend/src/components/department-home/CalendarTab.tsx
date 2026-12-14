"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { intlLocale } from "@/lib/i18n-core";
import { useStore } from "@/lib/store";
import { cyclesApi, type CycleItem, type CycleTask, type CycleView } from "@/lib/cyclesApi";
import { agentChoices, byMonth, dueParts, hourLabel, isUrgent, needsAttention, taskState, type TaskState } from "@/lib/cyclesLogic";
import type { DeptOffice } from "@/lib/departmentHomeLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { CalendarSettings } from "./CalendarSettings";

const dayFmt = (day: string, opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(intlLocale(), { timeZone: "UTC", ...opts }).format(new Date(`${day}T00:00:00Z`));

const badge: Record<TaskState, string> = {
  none: "", off: "bg-panel2 text-mute", on: "bg-accent-soft text-accent", paused: "bg-panel2 text-ink2", broken: "bg-err/10 text-err", agent_left: "bg-amber-500/10 text-amber-700",
};

/** «Calendario» of «Mi departamento»: the dates of the department's cycle for its country (business days and holidays
 *  already counted), each with its source and, where sources disagree, the «confirma con tu asesor» note; and the task an
 *  agent can do at each one, switched on with one click. The server decides who sees it and what each date is. */
export function CalendarTab({ office }: { office: DeptOffice }) {
  const { t, locale } = useT();
  const [view, setView] = useState<CycleView | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState("");
  const [open, setOpen] = useState("");
  const [showSettings, setShowSettings] = useState(false);
  const agents = useStore((s) => s.agents);

  const load = useCallback(() => {
    setErr(null);
    cyclesApi.view(office.id, locale).then(setView).catch((e) => { setErr(e); setView((v) => v); });
  }, [office.id, locale]);
  useEffect(load, [load]);

  const mine = useMemo(() => office.agents.map((id) => agents[id]).filter((a) => !!a && a.role !== "assistant"), [office.agents, agents]);

  const run = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key);
    try { await fn(); setErr(null); load(); } catch (e) { setErr(e); } finally { setBusy(""); }
  };

  if (!view) return err ? <ErrorNote err={err} onRetry={load} /> : <Loading />;
  const cal = view.calendar;
  const months = byMonth(view.items);
  const stateLabel = (s: TaskState) => t(`cyc.state.${s}`);

  return (
    <div className="grid gap-4" data-testid="dept-calendar">
      <section className="rounded-[10px] border border-line bg-panel p-3" aria-label={t("cyc.where")}>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 text-[13px] text-ink2">
            <p className="font-semibold text-ink" data-testid="cyc-country">
              {view.needs_country ? t("cyc.noCountry") : `${cal.name}${cal.region ? ` · ${cal.region}` : ""}`}
              {view.country_from && <span className="ml-2 text-[11.5px] font-normal text-mute">{t("cyc.inherited")}</span>}
            </p>
            {!view.needs_country && (
              <p className="mt-0.5 text-[12px] text-mute">
                {t("cyc.zone", { zone: view.timezone || "—" })}
                {cal.version && ` · ${t("cyc.version", { version: cal.version, date: cal.reviewed ?? "" })}`}
              </p>
            )}
          </div>
          <button type="button" data-testid="cyc-settings-toggle" className={btnGhost} aria-expanded={showSettings} onClick={() => setShowSettings((s) => !s)}>{t("cyc.settings")}</button>
        </div>
        {view.needs_country && <p className="mt-2 text-[12.5px] text-ink2" role="status">{t("cyc.noCountry.body")}</p>}
        {cal.approximate && !view.needs_country && <p className="mt-2 rounded-md bg-amber-500/10 px-2.5 py-1.5 text-[12.5px] text-amber-800" role="status" data-testid="cyc-approx">{t("cyc.approx")}</p>}
        {cal.status === "preliminary" && <p className="mt-2 rounded-md bg-amber-500/10 px-2.5 py-1.5 text-[12.5px] text-amber-800" role="status">{t("cyc.preliminary")}</p>}
        {cal.confirm && <p className="mt-2 text-[12px] text-mute">{cal.confirm}</p>}
        {!!cal.sources?.length && (
          <p className="mt-1 text-[11.5px] text-mute">{t("cyc.sources")}: {cal.sources.map((s, i) => (
            <span key={s.label}>{i > 0 && " · "}{s.url ? <a href={s.url} target="_blank" rel="noreferrer" className="text-accent hover:underline">{s.label}</a> : s.label}</span>
          ))}</p>
        )}
        {showSettings && <CalendarSettings view={view} onSaved={() => { setShowSettings(false); load(); }} />}
      </section>

      <ErrorNote err={err} onRetry={load} />

      {!!view.orphans.length && <p className="rounded-md bg-amber-500/10 px-3 py-2 text-[12.5px] text-amber-800" role="status" data-testid="cyc-orphans">{t("cyc.orphans", { n: view.orphans.length })}</p>}

      {view.items.length === 0 && <p className="text-[13px] text-mute" data-testid="cyc-empty">{t("cyc.empty")}</p>}

      {months.map((g) => (
        <section key={g.month} aria-label={dayFmt(`${g.month}-01`, { month: "long", year: "numeric" })} className="grid gap-2">
          <h2 className="text-[13px] font-semibold capitalize text-ink">{dayFmt(`${g.month}-01`, { month: "long", year: "numeric" })}</h2>
          <ul className="grid gap-2">
            {g.items.map((it) => (
              <Row key={it.event_id} it={it} office={office} agents={mine} busy={busy} open={open === it.event_id}
                onOpen={() => setOpen(open === it.event_id ? "" : it.event_id)} stateLabel={stateLabel} run={run} locale={locale} />
            ))}
          </ul>
        </section>
      ))}

      {!!view.holidays.length && (
        <section className="grid gap-1" aria-label={t("cyc.holidays")}>
          <h2 className="text-[13px] font-semibold text-ink">{t("cyc.holidays")} <ConceptHelp id="cycles" className="ml-1.5" /></h2>
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-ink2" data-testid="cyc-holidays">
            {view.holidays.map((h) => <li key={h.date}><span className="font-semibold">{dayFmt(h.date, { day: "numeric", month: "short" })}</span> {h.name}{h.origin === "company" && <span className="text-mute"> ({t("cyc.company")})</span>}</li>)}
          </ul>
        </section>
      )}
    </div>
  );
}

function Row({ it, office, agents, busy, open, onOpen, stateLabel, run, locale }: {
  it: CycleItem; office: DeptOffice; agents: { id: string; name: string; role: string }[]; busy: string; open: boolean; onOpen: () => void;
  stateLabel: (s: TaskState) => string; run: (key: string, fn: () => Promise<unknown>) => Promise<void>; locale: string;
}) {
  const { t } = useT();
  const task = it.task;
  const st = taskState(task);
  const due = dueParts(it.days_until);
  const key = it.event_id;
  return (
    <li data-testid={`cyc-item-${it.event_id}`} className={`rounded-[10px] border bg-panel p-3 ${isUrgent(it) ? "border-accent/50" : "border-line"}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[13.5px] font-semibold text-ink">{it.title}</p>
          <p className="text-[12px] text-mute">
            <span className="font-semibold text-ink2 capitalize">{dayFmt(it.date, { weekday: "short", day: "numeric", month: "short" })}</span> · {t(due.key, { n: due.n })}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {it.legal && <span className="rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent" data-testid="cyc-legal">{t("cyc.legal")}</span>}
          {it.confirm && <span className="rounded-full bg-amber-500/10 px-2 py-0.5 text-[11px] font-semibold text-amber-800" data-testid="cyc-confirm-badge">{t("cyc.confirmBadge")}</span>}
          {it.adjustable && <span className="rounded-full bg-panel2 px-2 py-0.5 text-[11px] text-mute">{t("cyc.adjustable")}</span>}
        </div>
      </div>
      {it.note && <p className="mt-1 text-[12.5px] text-ink2">{it.note}</p>}
      {it.confirm && <p className="mt-1 text-[12px] text-amber-800" data-testid="cyc-confirm">{it.confirm}</p>}
      {it.source && <p className="mt-1 text-[11.5px] text-mute">{t("cyc.source")}: {it.source}{it.reviewed && ` · ${t("cyc.reviewed", { date: it.reviewed })}`}</p>}

      {task && (
        <div className="mt-2 rounded-md bg-panel2 px-2.5 py-2" data-testid={`cyc-task-${it.event_id}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="min-w-0 text-[12.5px] text-ink2">
              <span className="font-semibold text-ink">{t("cyc.task")}</span> · {t("cyc.taskWhen", { date: dayFmt(task.date, { weekday: "short", day: "numeric", month: "short", ...(task.date.slice(0, 4) !== it.date.slice(0, 4) ? { year: "numeric" } : {}) }), hour: hourLabel(task.active?.hour ?? task.hour) })}
              {task.audience === "leader" && <span className="text-mute"> · {t("cyc.leaderOnly")}</span>}
            </p>
            <div className="flex flex-wrap items-center gap-1.5">
              {st !== "none" && <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${badge[st]}`} data-testid={`cyc-state-${it.event_id}`}>{stateLabel(st)}</span>}
              {st === "off" && <button type="button" data-testid={`cyc-on-${it.event_id}`} disabled={!!busy} className={btnPrimary} onClick={() => run(key, () => cyclesApi.activate(office.id, it.event_id, { locale }))}>{t("cyc.activate")}</button>}
              {(st === "on" || st === "agent_left") && <button type="button" disabled={!!busy} className={btnGhost} onClick={() => run(key, () => cyclesApi.patch(office.id, it.event_id, { enabled: false }))}>{t("cyc.pause")}</button>}
              {st === "paused" && <button type="button" disabled={!!busy} className={btnGhost} onClick={() => run(key, () => cyclesApi.patch(office.id, it.event_id, { enabled: true }))}>{t("cyc.resume")}</button>}
              {st === "broken" && <button type="button" data-testid={`cyc-redo-${it.event_id}`} disabled={!!busy} className={btnPrimary} onClick={() => run(key, () => cyclesApi.activate(office.id, it.event_id, { locale }))}>{t("cyc.redo")}</button>}
              {task.active && st !== "broken" && <button type="button" className={btnGhost} aria-expanded={open} onClick={onOpen}>{t("cyc.edit")}</button>}
              {task.active && <button type="button" disabled={!!busy} className={btnGhost} onClick={() => run(key, () => cyclesApi.remove(office.id, it.event_id))}>{t("cyc.remove")}</button>}
            </div>
          </div>
          <p className="mt-1 line-clamp-2 text-[12px] text-mute">{task.text}</p>
          {task.folder && <p className="text-[11.5px] text-mute">{t("cyc.lands", { folder: task.folder })}</p>}
          {needsAttention(st, task) && <p className="mt-1 text-[12px] text-amber-800" role="status" data-testid={`cyc-attention-${it.event_id}`}>{t(`cyc.attention.${st}`)}</p>}
          {open && task.active && <TaskEditor it={it} task={task} office={office} agents={agents} busy={busy} run={run} />}
        </div>
      )}
    </li>
  );
}

function TaskEditor({ it, task, office, agents, busy, run }: {
  it: CycleItem; task: CycleTask; office: DeptOffice; agents: { id: string; name: string; role: string }[]; busy: string;
  run: (key: string, fn: () => Promise<unknown>) => Promise<void>;
}) {
  const { t } = useT();
  const a = task.active!;
  const [agent, setAgent] = useState(a.agent_state === "left" ? "" : a.agent_id);
  const [hour, setHour] = useState(a.hour);
  const [offset, setOffset] = useState(a.offset_bdays);
  const [text, setText] = useState(a.instruction);
  const choices = useMemo(() => agentChoices(agents, task.agent_role), [agents, task.agent_role]);
  const save = () => run(it.event_id, () => cyclesApi.patch(office.id, it.event_id, { agent_id: agent, hour, offset_bdays: offset, instruction: text }));
  const lbl = "grid gap-1 text-[12px] font-semibold text-ink2";
  return (
    <div className="mt-2 grid gap-2 border-t border-line pt-2" data-testid={`cyc-editor-${it.event_id}`}>
      <div className="grid gap-2 sm:grid-cols-3">
        <label className={lbl}>{t("cyc.agent")}
          <select className={inputCls} value={agent} onChange={(e) => setAgent(e.target.value)}>
            <option value="">{t("cyc.agent.assistant")}</option>
            {choices.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select>
        </label>
        <label className={lbl}>{t("cyc.hour")}
          <select className={inputCls} value={hour} onChange={(e) => setHour(Number(e.target.value))}>
            {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hourLabel(h)}</option>)}
          </select>
        </label>
        <label className={lbl}>{t("cyc.offset")}
          <input type="number" className={inputCls} min={-30} max={30} value={offset} onChange={(e) => setOffset(Math.max(-30, Math.min(30, Number(e.target.value) || 0)))} />
        </label>
      </div>
      <p className="text-[11.5px] text-mute">{t("cyc.offset.hint")}</p>
      <label className={lbl}>{t("cyc.instruction")}
        <textarea className={`${inputCls} min-h-24`} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <p className="text-[11.5px] text-mute">{t("cyc.instruction.hint")}</p>
      <div><button type="button" className={btnPrimary} disabled={!!busy || !text.trim()} onClick={save}>{t("cyc.save")}</button></div>
    </div>
  );
}
