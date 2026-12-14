"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useMemo, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { intlLocale } from "@/lib/i18n-core";
import { useStore } from "@/lib/store";
import { observabilityApi, type SessionRow, type SessionTrace } from "@/lib/observabilityApi";
import {
  activityCsv, activityStatus, agentTookPart, byDay, filterActivity, inBranch, NO_FILTER, peopleOf, type ActivityFilter, type DeptOffice,
} from "@/lib/departmentHomeLogic";
import { TraceDetail } from "../direction/TracesPanel";
import { btnGhost } from "../org/shared";
import { Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

const dayLabel = (day: string) => new Intl.DateTimeFormat(intlLocale(), { weekday: "long", day: "numeric", month: "long" }).format(new Date(`${day}T12:00:00`));
type Full = { trace: SessionTrace; access: string };
const field = "rounded-md border border-line bg-panel px-2.5 py-1.5 text-[12.5px] text-ink";
/** At most this many conversations are opened at once to find the ones an agent took part in. */
const AGENT_SCAN = 40;

/** «Actividad»: what the agents and the people of the department did, newest first: requests, deliverables, approvals and
 *  tool uses. Each line opens its conversation trace (what the server lets this person read, already redacted). Filters by
 *  person, agent and date; the list can be downloaded and each conversation exports on its own. */
export function ActivityTab({ office, branch }: { office: DeptOffice; branch: DeptOffice[] }) {
  const { t } = useT();
  const agents = useStore((s) => s.agents);
  const [rows, setRows] = useState<SessionRow[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [f, setF] = useState<ActivityFilter>(NO_FILTER);
  const [open, setOpen] = useState("");
  const [full, setFull] = useState<Record<string, Full>>({});
  const [openErr, setOpenErr] = useState<unknown>(null);
  const [scanning, setScanning] = useState(false);

  const ids = useMemo(() => new Set(branch.map((b) => b.id)), [branch]);
  const load = useCallback(async () => {
    setRows(null);
    try { setRows(inBranch((await observabilityApi.traces("branch")).sessions, ids)); setErr(null); } catch (e) { setErr(e); }
  }, [ids]);
  useEffect(() => { void load(); }, [load]);

  const agentName = f.agent ? agents[f.agent]?.name ?? "" : "";
  // an agent was picked: open (a bounded number of) the conversations that pass the other filters and keep the ones it took part in
  const preFiltered = useMemo(() => filterActivity(rows ?? [], { ...f, agent: "" }).slice(0, AGENT_SCAN), [rows, f]);
  useEffect(() => {
    if (!f.agent) return;
    const missing = preFiltered.filter((r) => !full[r.request_id]);
    if (missing.length === 0) return;
    let live = true;
    setScanning(true);
    void Promise.all(missing.map((r) => observabilityApi.trace(r.request_id).then((x) => [r.request_id, x] as const).catch(() => null)))
      .then((got) => { if (live) setFull((m) => ({ ...m, ...Object.fromEntries(got.filter((g): g is readonly [string, Full] => !!g)) })); })
      .finally(() => { if (live) setScanning(false); });
    return () => { live = false; };
  }, [f.agent, preFiltered]); // eslint-disable-line react-hooks/exhaustive-deps

  const agentSet = useMemo(() => {
    if (!f.agent) return null;
    return new Set(preFiltered.filter((r) => full[r.request_id] && agentTookPart(full[r.request_id].trace, agentName)).map((r) => r.request_id));
  }, [f.agent, preFiltered, full, agentName]);

  const shown = useMemo(() => {
    const base = filterActivity(rows ?? [], f, agentSet);
    return f.agent ? base.filter((r) => agentSet?.has(r.request_id)) : base;
  }, [rows, f, agentSet]);
  const days = useMemo(() => byDay(shown), [shown]);
  const people = useMemo(() => peopleOf(rows ?? []), [rows]);
  const set = (p: Partial<ActivityFilter>) => setF((x) => ({ ...x, ...p }));
  const dirty = JSON.stringify(f) !== JSON.stringify(NO_FILTER);

  const toggle = async (id: string) => {
    if (open === id) { setOpen(""); return; }
    setOpen(id); setOpenErr(null);
    try { if (!full[id]) { const r = await observabilityApi.trace(id); setFull((m) => ({ ...m, [id]: r })); } }
    catch (e) { setOpenErr(e); }
  };

  const download = () => {
    const csv = activityCsv(shown, [t("dh.act.csv.when"), t("dh.act.csv.what"), t("dh.act.csv.who"), t("dh.act.csv.dept"), t("dh.act.csv.state")]);
    const url = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url; a.download = `actividad-${office.id}.csv`; a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="grid gap-4" data-testid="dept-activity">
      <p className="text-[13px] text-mute">{t("dh.act.hint")} <ConceptHelp id="trace" className="ml-1.5" /></p>
      <div className="flex flex-wrap items-end gap-3" role="search" aria-label={t("dh.act.filters")}>
        <label className="grid gap-1 text-[12px] font-semibold text-ink2">{t("dh.act.person")}
          <select data-testid="dept-act-person" value={f.person} onChange={(e) => set({ person: e.target.value })} className={field}>
            <option value="">{t("dh.act.anyone")}</option>
            {people.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-[12px] font-semibold text-ink2">{t("dh.act.agent")}
          <select data-testid="dept-act-agent" value={f.agent} onChange={(e) => set({ agent: e.target.value })} className={field}>
            <option value="">{t("dh.act.anyAgent")}</option>
            {office.agents.map((id) => <option key={id} value={id}>{agents[id]?.name ?? id}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-[12px] font-semibold text-ink2">{t("dh.act.from")}
          <input type="date" data-testid="dept-act-from" value={f.from} max={f.to || undefined} onChange={(e) => set({ from: e.target.value })} className={field} />
        </label>
        <label className="grid gap-1 text-[12px] font-semibold text-ink2">{t("dh.act.to")}
          <input type="date" data-testid="dept-act-to" value={f.to} min={f.from || undefined} onChange={(e) => set({ to: e.target.value })} className={field} />
        </label>
        <label className="grid min-w-[160px] flex-1 gap-1 text-[12px] font-semibold text-ink2">{t("dh.act.search")}
          <input type="search" data-testid="dept-act-text" value={f.text} onChange={(e) => set({ text: e.target.value })} placeholder={t("dh.act.search.ph")} className={field} />
        </label>
        {dirty && <button type="button" className={btnGhost} onClick={() => setF(NO_FILTER)}>{t("dh.act.clear")}</button>}
        <button type="button" data-testid="dept-act-export" className={btnGhost} disabled={shown.length === 0} onClick={download}>{t("dh.act.export")}</button>
      </div>
      {scanning && <p role="status" className="text-[12px] text-mute">{t("dh.act.scanning")}</p>}
      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "trace.err.load" }} />}
      {!rows && err == null && <Loading rows={4} />}
      {rows && shown.length === 0 && !scanning && <p className="rounded-[10px] border border-dashed border-line px-4 py-6 text-center text-[13px] text-mute" data-testid="dept-act-empty">{t(dirty ? "dh.act.noMatch" : "dh.act.none")}</p>}
      {days.map((g) => (
        <section key={g.day || "x"} aria-label={g.day} data-testid="dept-act-day">
          <h3 className="mb-1.5 text-[12px] font-semibold uppercase tracking-wide text-mute">{g.day ? dayLabel(g.day) : ""}</h3>
          <ul className="divide-y divide-line overflow-hidden rounded-[10px] border border-line bg-panel">
            {g.rows.map((r) => {
              const st = activityStatus(r.status);
              const x = full[r.request_id];
              return (
                <li key={r.request_id} data-testid={`dept-act-${r.request_id}`}>
                  <button type="button" aria-expanded={open === r.request_id} onClick={() => void toggle(r.request_id)} className="flex min-h-12 w-full flex-wrap items-center gap-x-3 gap-y-0.5 px-3.5 py-2.5 text-left hover:bg-panel2">
                    <span className="min-w-0 flex-1 basis-56">
                      <span className="block truncate text-[13.5px] font-semibold text-ink">{r.title}</span>
                      <span className="block truncate text-[12px] text-mute">
                        {[r.asked_by, r.office_name].filter(Boolean).join(" · ")}
                        {x ? ` · ${t("dh.act.counts", { tools: x.trace.totals.tool_calls, approvals: x.trace.totals.approvals })}` : ""}
                      </span>
                    </span>
                    <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${st === "done" ? "bg-emerald-50 text-emerald-700" : st === "waiting" ? "bg-accent-soft text-accent" : st === "failed" ? "bg-red-50 text-red-600" : "bg-panel2 text-mute"}`}>{t(`dh.act.state.${st}`)}</span>
                    <span className="text-[12px] text-mute">{fmtDateTime(r.created_at)}</span>
                  </button>
                  {open === r.request_id && (
                    <div className="border-t border-line bg-bg px-3 py-3">
                      {openErr != null && <ErrorNote err={openErr} context={{ fallbackKey: "trace.err.open" }} />}
                      {!x && openErr == null && <Loading rows={2} />}
                      {x && <TraceDetail sel={x} onClose={() => setOpen("")} onError={setOpenErr} />}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
