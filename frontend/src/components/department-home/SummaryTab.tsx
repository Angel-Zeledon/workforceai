"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { call } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { useCan } from "@/lib/session";
import { gov } from "../admin/governanceApi";
import { observabilityApi, type SessionRow } from "@/lib/observabilityApi";
import { itemDecidable, type ApprovalInbox, type InboxItem } from "@/lib/inboxLogic";
import { waitingParts } from "@/lib/directionLogic";
import {
  awaitingOf, budgetFigure, inBranch, requestsThisWeek, reviewedOnTimePct, workingNow, type DeptOffice, type DeptTab,
} from "@/lib/departmentHomeLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { DeptScene } from "./DeptScene";
import { UpcomingCycle } from "./UpcomingCycle";
import { HrLegalLink } from "../hrlegal/HrLegalLink";
import { isHrLegalOffice } from "@/lib/hrLegalLogic";

/** «Resumen»: the department's 3D office in a small card, how many agents and people it has, four figures and what waits
 *  for the leader's approval. Everything comes from the same places as the rest of the app (approvals, traces, budget). */
export function SummaryTab({ office, branch, onGo }: { office: DeptOffice; branch: DeptOffice[]; onGo: (k: DeptTab) => void }) {
  const { t } = useT();
  const canDecide = useCan("approvals:decide");
  const states = useStore((s) => s.agents);
  const [now] = useState(() => Date.now());
  const [inbox, setInbox] = useState<InboxItem[] | null>(null);
  const [sessions, setSessions] = useState<SessionRow[] | null>(null);
  const [budget, setBudget] = useState<{ limit_usd: number; used_pct: number; status: string } | null | undefined>(undefined);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState("");

  const ids = useMemo(() => new Set(branch.map((b) => b.id)), [branch]);
  const loadInbox = useCallback(async () => {
    try { setInbox((await call<ApprovalInbox>("GET", "/approvals/inbox")).items); setErr(null); } catch (e) { setErr(e); setInbox([]); }
  }, []);
  useEffect(() => { void loadInbox(); }, [loadInbox]);
  useEffect(() => {
    let live = true;
    observabilityApi.traces("branch").then((r) => live && setSessions(r.sessions)).catch(() => live && setSessions([]));
    gov.myDepartments().then((r) => live && setBudget(r.departments.find((d) => d.id === office.id) ?? null)).catch(() => live && setBudget(null));
    return () => { live = false; };
  }, [office.id]);

  const waiting = useMemo(() => awaitingOf(inbox ?? [], ids), [inbox, ids]);
  const agentIds = office.agents;
  const working = workingNow(agentIds, Object.fromEntries(agentIds.map((id) => [id, states[id]?.state])));
  const week = sessions ? requestsThisWeek(inBranch(sessions, ids), now) : null;
  const onTime = inbox ? reviewedOnTimePct(waiting, now) : null;
  const pct = budget === undefined ? undefined : budgetFigure(budget);
  const subs = Math.max(0, branch.length - 1);
  const name = office.general ? t("offices.general") : office.name;
  const people = office.member_count;

  const approve = async (it: InboxItem) => {
    setBusy(it.id);
    try { await call("POST", `/approvals/${encodeURIComponent(it.id)}/decision`, { decision: "approve" }); setErr(null); await loadInbox(); }
    catch (e) { setErr(e); } finally { setBusy(""); }
  };

  const figure = (testid: string, label: string, value: string, hint?: string, go?: DeptTab) => (
    <li key={testid} data-testid={testid} className="rounded-[10px] border border-line bg-panel p-3.5">
      <p className="text-[12px] font-semibold text-mute">{label}</p>
      <p className="mt-1 font-display text-[24px] font-semibold leading-none text-ink">{value}</p>
      {hint && <p className="mt-1.5 text-[11.5px] text-mute">{hint}</p>}
      {go && <button type="button" onClick={() => onGo(go)} className="mt-1.5 text-[12px] font-semibold text-accent hover:underline">{t("dh.sum.see")}</button>}
    </li>
  );

  return (
    <div className="grid gap-5" data-testid="dept-summary">
      <div className="flex flex-wrap items-start gap-4">
        <DeptScene officeId={office.id} name={name} agentIds={agentIds} />
        <div className="min-w-[220px] flex-1">
          <p data-testid="dept-sum-line" className="text-[15px] font-semibold text-ink">
            {[t("dh.sum.agents", { count: agentIds.length }), t("count.working", { count: working }), t("dh.sum.people", { count: people })].join(" · ")}
          </p>
          <p className="mt-1 text-[12.5px] text-mute">{t("dh.sum.hint")}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" className={btnGhost} onClick={() => onGo("people")}>{t("dh.tab.people")}</button>
            <button type="button" className={btnGhost} onClick={() => onGo("agents")}>{t("dh.tab.agents")}</button>
            <button type="button" className={btnGhost} onClick={() => onGo("activity")}>{t("dh.tab.activity")}</button>
          </div>
        </div>
      </div>

      {isHrLegalOffice(office.name) && <HrLegalLink testid="dept-hrlegal-link" />}

      <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label={t("dh.sum.figures")}>
        {figure("dept-fig-budget", t("dh.fig.budget"), pct === undefined ? "…" : pct === null ? t("dh.fig.noCap") : `${pct}%`, pct === null ? t("dh.fig.noCap.hint") : t("dh.fig.budget.hint"), "budget")}
        {figure("dept-fig-requests", t("dh.fig.requests"), week === null ? "…" : String(week), t("dh.fig.requests.hint"), "activity")}
        {figure("dept-fig-ontime", t("dh.fig.ontime"), onTime === null ? "…" : `${onTime}%`, t("dh.fig.ontime.hint"))}
        {figure("dept-fig-subs", t("dh.fig.subs"), String(subs), t("dh.fig.subs.hint"), "subs")}
      </ul>

      <UpcomingCycle officeId={office.id} canManage={office.can_manage} onGo={onGo} />

      <section aria-label={t("dh.wait.title")} data-testid="dept-awaiting">
        <h2 className="text-[14px] font-semibold text-ink">{t("dh.wait.title")} <ConceptHelp id="approval" className="ml-1.5" />{waiting.length > 0 && <span className="ml-2 rounded-full bg-accent-soft px-2 py-0.5 text-[11.5px] font-semibold text-accent">{waiting.length}</span>}</h2>
        {err != null && <div className="mt-2"><ErrorNote err={err} onRetry={() => void loadInbox()} context={{ fallbackKey: "dh.wait.err" }} /></div>}
        {inbox === null && <p className="mt-2 text-[13px] text-mute">{t("org.loading")}</p>}
        {inbox && waiting.length === 0 && <p className="mt-2 rounded-[10px] border border-dashed border-line px-4 py-5 text-center text-[13px] text-mute" data-testid="dept-awaiting-empty">{t("dh.wait.none")}</p>}
        {waiting.length > 0 && (
          <ul className="mt-2 divide-y divide-line overflow-hidden rounded-[10px] border border-line bg-panel">
            {waiting.slice(0, 6).map((it) => {
              const w = waitingParts(it.created_at, now);
              const decidable = itemDecidable(it, canDecide) && !it.high_risk;
              return (
                <li key={it.id} data-testid={`dept-awaiting-${it.id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-3.5 py-2.5">
                  <div className="min-w-0 flex-1 basis-56">
                    <p className="truncate text-[13.5px] font-semibold text-ink">{it.title}</p>
                    <p className="truncate text-[12px] text-mute">{[states[it.agent_id]?.name, t(w.unit === "lt1h" ? "dh.wait.lt1h" : w.unit === "hours" ? "dh.wait.hours" : "dh.wait.days", { n: w.n })].filter(Boolean).join(" · ")}</p>
                  </div>
                  <div className="flex gap-2">
                    <Link href={`/approvals/${encodeURIComponent(it.id)}`} prefetch={false} className={btnGhost}>{t("dh.wait.see")}</Link>
                    {decidable && <button type="button" data-testid={`dept-approve-${it.id}`} disabled={busy === it.id} onClick={() => void approve(it)} className={btnPrimary}>{t("dh.wait.approve")}</button>}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {waiting.length > 6 && <p className="mt-2"><Link href="/needs-you" prefetch={false} className="text-[12.5px] font-semibold text-accent hover:underline">{t("dh.wait.all", { n: waiting.length })}</Link></p>}
      </section>
    </div>
  );
}
