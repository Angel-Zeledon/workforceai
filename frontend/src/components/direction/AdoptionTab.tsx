"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { directionApi } from "@/lib/directionApi";
import { ADOPTION_RANGES, activePct, barPct, decisionTimeParts, downloadText, notStartedCsv, weekLabel, weeksCsv, type AdoptionDept, type AdoptionReport } from "@/lib/adoptionLogic";
import { Icon } from "../icons";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

/**
 * Adopción: how each department uses the platform over the last weeks (active people, conversations, finished requests,
 * approvals decided and how long they took, agents most used) and who has not started yet, so the lead can help them.
 * Use only, never savings. Counts and names, never the content of any work. Server: GET /direction/adoption.
 */
export function AdoptionTab() {
  const { t, locale } = useT();
  const [weeks, setWeeks] = useState<number>(8);
  const [office, setOffice] = useState("");
  const [report, setReport] = useState<AdoptionReport | null>(null);
  const [options, setOptions] = useState<{ id: string; name: string; general: boolean }[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const seq = useRef(0);

  const load = useCallback(async () => {
    const mine = ++seq.current;
    try {
      const r = await directionApi.adoption(weeks, office);
      if (mine !== seq.current) return; // an older answer arriving late
      setReport(r);
      setErr(null);
      if (!office) setOptions(r.departments.map((d) => ({ id: d.id, name: d.name, general: d.general })));
    } catch (e) {
      if (mine === seq.current) setErr(e);
    }
  }, [weeks, office]);
  useEffect(() => { void load(); }, [load]);

  const depts = report?.departments ?? [];
  const name = (d: { name: string; general: boolean }) => (d.general ? t("offices.general") : d.name);
  const stamp = () => new Date().toISOString().slice(0, 10);
  const exportWeeks = () => downloadText(`${t("adop.csv.file.weeks")}-${stamp()}.csv`, weeksCsv(depts.map((d) => ({ ...d, name: name(d) })), {
    department: t("adop.csv.department"), week: t("adop.csv.week"), people: t("adop.stat.people"), active: t("adop.col.active"), conversations: t("adop.col.conversations"),
    done: t("adop.col.done"), decided: t("adop.col.decided"), hours: t("adop.csv.hours"), general: t("offices.general") }));
  const exportPeople = () => downloadText(`${t("adop.csv.file.people")}-${stamp()}.csv`, notStartedCsv(depts.map((d) => ({ ...d, name: name(d) })), {
    department: t("adop.csv.department"), person: t("adop.csv.person"), general: t("offices.general") }));
  const byName = report?.person_detail === true; // per-person detail only when the company enabled it in Administración
  const anyNames = byName && depts.some((d) => d.not_started.length > 0);

  return (
    <div data-testid="adoption-tab" className="mx-auto max-w-5xl space-y-3 px-4 py-4 sm:px-6">
      <div className="flex flex-wrap items-center gap-2">
        {options.length > 1 && (
          <label className="flex min-w-0 items-center gap-2 text-[12.5px] text-ink2">
            <span className="shrink-0">{t("adop.filter.dept")}</span>
            <select data-testid="adoption-office" value={office} onChange={(e) => setOffice(e.target.value)}
              className="min-h-9 min-w-0 rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink">
              <option value="">{t("adop.filter.all")}</option>
              {options.map((o) => <option key={o.id} value={o.id}>{name(o)}</option>)}
            </select>
          </label>
        )}
        <div role="group" aria-label={t("adop.filter.range")} className="flex rounded-[10px] border border-line bg-panel p-0.5 text-[12.5px] font-medium">
          {ADOPTION_RANGES.map((n) => (
            <button key={n} type="button" data-testid={`adoption-range-${n}`} aria-pressed={weeks === n} onClick={() => setWeeks(n)}
              className={`min-h-9 rounded-[8px] px-3 transition ${weeks === n ? "bg-accent text-white" : "text-ink2 hover:bg-panel2"}`}>{t("adop.filter.weeks", { n })}</button>
          ))}
        </div>
        {depts.length > 0 && (
          <div className="ml-auto flex flex-wrap gap-2">
            <Btn data-testid="adoption-csv-weeks" onClick={exportWeeks}>{t("adop.csv.weeks")}</Btn>
            {anyNames && <Btn data-testid="adoption-csv-people" onClick={exportPeople}>{t("adop.csv.people")}</Btn>}
          </div>
        )}
      </div>
      <p className="text-[12.5px] text-mute">{t("adop.note")}</p>
      {report && !byName && <p data-testid="adoption-aggregated" className="text-[12.5px] text-mute">{t("outcome.adop.aggregated")}</p>}
      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "adop.err.load" }} />}
      {!report && err == null && <Loading rows={4} />}
      <ul className="grid gap-3" data-testid="adoption-list">
        {depts.map((d) => <DeptCard key={d.id} d={d} locale={locale} title={name(d)} />)}
      </ul>
    </div>
  );
}

function DeptCard({ d, locale, title }: { d: AdoptionDept; locale: string; title: string }) {
  const { t } = useT();
  const last = d.weeks[d.weeks.length - 1];
  const max = Math.max(1, d.people, ...d.weeks.map((w) => w.active_people));
  const dec = decisionTimeParts(d.totals.avg_decision_hours);
  const decText = dec.unit === "none" ? t("adop.none") : dec.unit === "min" ? t("adop.time.min", { n: dec.n }) : t("adop.time.hours", { n: dec.n });
  const chartLabel = t("adop.chart.label", { name: title, n: d.weeks.length });
  if (d.suppressed) {
    return (
      <li data-testid={`adoption-card-${d.id}`} data-suppressed="true" className="rounded-[10px] border border-line bg-panel p-4">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="min-w-0 truncate text-[15px] font-semibold text-ink">{title}</h2>
          <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2"><Icon name="lock" size={11} />{t("adop.small.badge")}</span>
        </div>
        <p data-testid={`adoption-small-${d.id}`} className="mt-1 text-[13px] leading-relaxed text-ink2">{t("adop.small.body", { n: d.min_group ?? 5, people: d.people })}</p>
      </li>
    );
  }
  return (
    <li data-testid={`adoption-card-${d.id}`} className="rounded-[10px] border border-line bg-panel p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="min-w-0 truncate text-[15px] font-semibold text-ink">{title}</h2>
        {d.counts_only && (
          <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2">
            <Icon name="lock" size={11} />{t("adop.private")}
          </span>
        )}
      </div>
      <p data-testid={`adoption-headline-${d.id}`} className="mt-1 text-[13.5px] text-ink">
        {t("adop.headline", { n: last?.active_people ?? 0, total: d.people, pct: activePct(last?.active_people ?? 0, d.people) })}
      </p>

      <div role="img" aria-label={chartLabel} data-testid={`adoption-chart-${d.id}`} className="mt-3 flex h-28 items-end gap-1 sm:gap-1.5">
        {d.weeks.map((w) => (
          <div key={w.start} title={t("adop.bar.title", { week: weekLabel(w.start, locale), n: w.active_people })} className="flex h-full min-w-0 flex-1 flex-col justify-end">
            <span className="mb-0.5 text-center text-[10.5px] leading-none text-mute">{w.active_people}</span>
            <div className="w-full rounded-t-[4px] bg-accent" style={{ height: `${barPct(w.active_people, max) * 0.78}%` }} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex gap-1 sm:gap-1.5" aria-hidden>
        {d.weeks.map((w, i) => (
          <span key={w.start} className="min-w-0 flex-1 truncate text-center text-[10px] text-mute">{d.weeks.length > 8 && i % 2 === 1 ? "" : weekLabel(w.start, locale)}</span>
        ))}
      </div>

      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-[12.5px] sm:grid-cols-4">
        <Stat label={t("adop.stat.people")} value={String(d.people)} />
        <Stat label={t("adop.stat.active")} value={String(d.active_people_range)} />
        <Stat label={t("adop.stat.conversations")} value={String(d.totals.conversations)} />
        <Stat label={t("adop.stat.done")} value={String(d.totals.requests_done)} />
        <Stat label={t("adop.stat.decided")} value={String(d.totals.approvals_decided)} />
        <Stat label={t("adop.stat.decisionTime")} value={decText} />
        {d.trained != null && <Stat label={t("fix8.stat.trained")} value={t("adop.certified.of", { n: d.trained, total: d.people })} />}
        {d.certified != null && <Stat label={t("adop.stat.certified")} value={t("adop.certified.of", { n: d.certified, total: d.people })} />}
        <Stat label={t("adop.stat.agents")} value={String(d.agents_used)} />
      </dl>

      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[420px] border-collapse text-left text-[12.5px]" data-testid={`adoption-table-${d.id}`}>
          <thead>
            <tr className="border-b border-line text-mute">
              <th scope="col" className="py-1.5 pr-3 font-medium">{t("adop.col.week")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("adop.col.active")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("adop.col.conversations")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("adop.col.done")}</th>
              <th scope="col" className="px-2 py-1.5 text-right font-medium">{t("adop.col.decided")}</th>
              <th scope="col" className="py-1.5 pl-2 text-right font-medium">{t("adop.col.time")}</th>
            </tr>
          </thead>
          <tbody>
            {[...d.weeks].reverse().map((w) => {
              const p = decisionTimeParts(w.avg_decision_hours);
              return (
                <tr key={w.start} className="border-b border-line/60 text-ink">
                  <th scope="row" className="py-1.5 pr-3 font-normal text-ink2">{weekLabel(w.start, locale)}</th>
                  <td className="px-2 py-1.5 text-right">{w.active_people}</td>
                  <td className="px-2 py-1.5 text-right">{w.conversations}</td>
                  <td className="px-2 py-1.5 text-right">{w.requests_done}</td>
                  <td className="px-2 py-1.5 text-right">{w.approvals_decided}</td>
                  <td className="py-1.5 pl-2 text-right">{p.unit === "none" ? "—" : p.unit === "min" ? t("adop.time.min", { n: p.n }) : t("adop.time.hours", { n: p.n })}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {d.top_agents.length > 0 && (
        <div className="mt-3">
          <h3 className="text-[12.5px] font-semibold text-ink2">{t("adop.agents.title")}</h3>
          <ul className="mt-1 flex flex-wrap gap-1.5" data-testid={`adoption-agents-${d.id}`}>
            {d.top_agents.map((a) => (
              <li key={a.agent_id} className="rounded-full bg-panel2 px-2.5 py-1 text-[12px] text-ink2">{a.name || a.agent_id} <b className="text-ink">{a.uses}</b></li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-3" data-testid={`adoption-notstarted-${d.id}`}>
        {d.not_started_count === 0 ? (
          <p className="text-[12.5px] text-mute">{t("adop.notstarted.none")}</p>
        ) : (
          <>
            <h3 className="text-[12.5px] font-semibold text-ink2">{t(d.not_started_count === 1 ? "adop.notstarted.one" : "adop.notstarted.other", { n: d.not_started_count })}</h3>
            {d.not_started.length > 0
              ? <p className="mt-1 text-[12.5px] leading-relaxed text-ink">{d.not_started.map((p) => p.name || p.user_id).join(", ")}</p>
              : <p className="mt-1 text-[12.5px] text-mute">{t("adop.notstarted.hidden")}</p>}
          </>
        )}
      </div>
    </li>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="truncate text-mute">{label}</dt>
      <dd className="font-semibold text-ink">{value}</dd>
    </div>
  );
}
