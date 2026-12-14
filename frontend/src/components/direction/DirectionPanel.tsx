"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { fmtUsd } from "@/lib/i18n-core";
import { go } from "@/lib/navBridge";
import { directionApi } from "@/lib/directionApi";
import { useCurrentOffice } from "@/lib/currentOffice";
import { ALL_OFFICES } from "@/lib/currentOfficeLogic";
import { attentionCount, enterHref, hasTree, isStale, leadsLine, sortRows, waitingParts, type DirectionRow, type DirectionSort } from "@/lib/directionLogic";
import { PageHeader } from "../nav/ui2";
import { Icon } from "../icons";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";
import { useViewer } from "../connections/shared";
import { AdoptionTab } from "./AdoptionTab";
import { PilotsPanel } from "./PilotsPanel";
import { DirectionTree } from "./DirectionTree";
import { OutcomesPanel } from "./OutcomesPanel";
import { ChargebackPanel } from "./ChargebackPanel";
import { AccessReviewPanel } from "./AccessReviewPanel";
import { RolloutPanel } from "./RolloutPanel";
import { AnnualBudgetPanel } from "./AnnualBudgetPanel";
import { ApprovalSlaPanel } from "./ApprovalSlaPanel";
import { WriteAllowances } from "../security/WriteAllowances";
import { SloPanel } from "./SloPanel";
import { TracesPanel } from "./TracesPanel";
import { useMyFunctions } from "@/lib/useMyFunctions";
import { showArea } from "@/lib/functionsLogic";

/**
 * Panel de dirección: every department (General included) on one screen so the owner and the admins know where to look
 * first, and can enter any of them. Counts and names only: it never shows what a department is working on.
 * Server: GET /direction/departments (owner and admins; anyone else is told they cannot).
 */
export function DirectionPanel() {
  const { t } = useT();
  const { choose } = useCurrentOffice();
  const [rows, setRows] = useState<DirectionRow[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [sort, setSort] = useState<DirectionSort>("attention");
  const [now, setNow] = useState(() => Date.now());
  const { isAdmin } = useViewer();
  const held = useMyFunctions();
  // «Imputación» is for Finanzas and the business direction (the server decides; null while loading shows it)
  const adminTabs: DirTab[] = [
    "today", "outcomes", "adoption",
    ...(showArea(held, "billing") ? (["chargeback", "pilots", "budget"] as DirTab[]) : []), // «Pilotos» and «Presupuesto anual»: the business direction and finance
    ...(showArea(held, "direction") ? (["rollout", "sla"] as DirTab[]) : []), // «Despliegue por oleadas» and «Plazos de aprobación»: the business direction
    ...(showArea(held, "platform") ? (["service"] as DirTab[]) : []), // the objectives and the error budget: administration of the platform
    ...(showArea(held, "audit") ? (["traces", "reviews"] as DirTab[]) : []), // traces of any conversation and «Revisiones de acceso»: compliance and the business direction
  ];
  const [tab, setTab] = useState<DirTab>("today");
  useEffect(() => { const q = new URLSearchParams(window.location.search).get("tab"); if (q === "adopcion") setTab("adoption"); if (q === "resultados") setTab("outcomes"); if (q === "imputacion") setTab("chargeback"); if (q === "servicio") setTab("service"); if (q === "trazas") setTab("traces"); if (q === "revisiones") setTab("reviews"); if (q === "pilotos") setTab("pilots"); if (q === "despliegue") setTab("rollout"); if (q === "presupuesto") setTab("budget"); if (q === "plazos") setTab("sla"); }, []);
  const focusPilot = typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("pilot") ?? "";

  const load = useCallback(async () => {
    if (!isAdmin) return; // a department lead only has the adoption of their departments (the server decides what is theirs)
    try { setRows((await directionApi.list()).departments); setErr(null); setNow(Date.now()); } catch (e) { setErr(e); }
  }, [isAdmin]);
  useEffect(() => { void load(); }, [load]);

  const [view, setView] = useState<"tree" | "cards">("tree");
  const treeAvailable = rows ? hasTree(rows) : false; // an older server does not send the tree: only the cards
  const sorted = useMemo(() => (rows ? sortRows(rows, sort, now) : []), [rows, sort, now]);
  const waiting = rows ? attentionCount(rows) : 0;

  const enter = (r: DirectionRow) => { choose(r.general ? ALL_OFFICES : r.id); go(enterHref(r)); };
  const approvals = (r: DirectionRow) => { choose(r.general ? ALL_OFFICES : r.id); go("/needs-you"); };

  if (!isAdmin) {
    return (
      <div data-testid="direction-panel" className="h-full overflow-y-auto bg-bg">
        <PageHeader testid="direction-header" title={t("adop.title.lead")} description={t("adop.description.lead")} />
        <Tabs tab={tab === "outcomes" || tab === "chargeback" || tab === "reviews" || tab === "rollout" || tab === "sla" ? tab : "adoption"} setTab={setTab} kinds={["outcomes", "adoption", "chargeback", "reviews", "rollout", "sla"]} />
        {tab === "outcomes" ? <OutcomesPanel /> : tab === "chargeback" ? <ChargebackPanel /> : tab === "reviews" ? <AccessReviewPanel /> : tab === "rollout" ? <RolloutPanel /> : tab === "sla" ? <ApprovalSlaPanel /> : <AdoptionTab />}
      </div>
    );
  }

  return (
    <div data-testid="direction-panel" className="h-full overflow-y-auto bg-bg">
      <PageHeader testid="direction-header" title={t("dir.title")} help="deptTree" description={t("dir.description")}
        actions={tab === "today" && rows && rows.length > 1 ? (
          <div role="group" aria-label={t("dir.sort.label")} className="flex rounded-[10px] border border-line bg-panel p-0.5 text-[12.5px] font-medium">
            {(["attention", "name"] as const).map((s) => (
              <button key={s} type="button" data-testid={`direction-sort-${s}`} aria-pressed={sort === s} onClick={() => setSort(s)}
                className={`min-h-9 rounded-[8px] px-3 transition ${sort === s ? "bg-accent text-white" : "text-ink2 hover:bg-panel2"}`}>{t(`dir.sort.${s}`)}</button>
            ))}
          </div>
        ) : undefined} />
      <Tabs tab={tab} setTab={setTab} kinds={adminTabs} />
      {tab === "adoption" && <AdoptionTab />}
      {tab === "outcomes" && <OutcomesPanel />}
      {tab === "chargeback" && <ChargebackPanel />}
      {tab === "reviews" && <><AccessReviewPanel /><div className="mx-auto max-w-5xl px-4 py-4 sm:px-6"><WriteAllowances departments={(rows ?? []).map((r) => ({ id: r.id, name: r.general ? t("offices.general") : r.name }))} /></div></>}
      {tab === "service" && <SloPanel />}
      {tab === "traces" && <TracesPanel scopes={["all", "branch", "mine"]} />}
      {tab === "pilots" && <PilotsPanel focus={focusPilot} />}
      {tab === "rollout" && <RolloutPanel />}
      {tab === "budget" && <AnnualBudgetPanel />}
      {tab === "sla" && <ApprovalSlaPanel />}
      {tab === "today" && <div className="mx-auto max-w-5xl space-y-3 px-4 py-4 sm:px-6">
        {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "dir.err.load" }} />}
        {!rows && err == null && <Loading rows={4} />}
        {rows && (
          <p data-testid="direction-summary" className="text-[13.5px] text-ink2">
            {waiting === 0 ? t("dir.summary.calm") : t(waiting === 1 ? "dir.summary.one" : "dir.summary.other", { n: waiting })}
          </p>
        )}
        {rows && treeAvailable && (
          <div role="group" aria-label={t("branch.view.label")} className="flex w-fit rounded-[10px] border border-line bg-panel p-0.5 text-[12.5px] font-medium">
            {(["tree", "cards"] as const).map((v) => (
              <button key={v} type="button" data-testid={`direction-view-${v}`} aria-pressed={view === v} onClick={() => setView(v)}
                className={`min-h-9 rounded-[8px] px-3 transition ${view === v ? "bg-accent text-white" : "text-ink2 hover:bg-panel2"}`}>{t(`branch.view.${v}`)}</button>
            ))}
          </div>
        )}
        {rows && treeAvailable && view === "tree"
          ? <DirectionTree rows={rows} onEnter={enter} onChanged={() => void load()} />
          : <ul className="grid gap-3 lg:grid-cols-2" data-testid="direction-list">
              {sorted.map((r) => <Card key={r.id} r={r} now={now} onEnter={() => enter(r)} onApprovals={() => approvals(r)} />)}
            </ul>}
      </div>}
    </div>
  );
}

type DirTab = "today" | "adoption" | "outcomes" | "chargeback" | "reviews" | "service" | "traces" | "pilots" | "rollout" | "budget" | "sla";

function Tabs({ tab, setTab, kinds }: { tab: DirTab; setTab: (k: DirTab) => void; kinds: DirTab[] }) {
  const { t } = useT();
  return (
    <div role="tablist" aria-label={t("dir.tabs.label")} className="flex gap-1 border-b border-line bg-panel px-4 sm:px-6">
      {kinds.map((k) => (
        <button key={k} type="button" role="tab" aria-selected={tab === k} data-testid={`direction-tab-${k}`} onClick={() => setTab(k)}
          className={`min-h-11 border-b-2 px-3 text-[13.5px] font-medium transition ${tab === k ? "border-accent text-accent" : "border-transparent text-ink2 hover:text-ink"}`}>{k === "chargeback" ? t("chargeback.tab") : k === "pilots" ? t("pilot.tab") : k === "rollout" ? t("ro.tab") : k === "budget" ? t("ab.tab") : k === "sla" ? t("sla.tab") : t(`dir.tab.${k}`)}</button>
      ))}
    </div>
  );
}

function Card({ r, now, onEnter, onApprovals }: { r: DirectionRow; now: number; onEnter: () => void; onApprovals: () => void }) {
  const { t } = useT();
  const leads = leadsLine(r);
  const stale = isStale(r.oldest_pending_at, now);
  const w = waitingParts(r.oldest_pending_at, now);
  const name = r.general ? t("offices.general") : r.name;
  return (
    <li data-testid={`direction-card-${r.id}`} data-attention={r.needs_attention || undefined}
      className={`flex flex-col gap-3 rounded-[10px] border bg-panel p-4 ${r.needs_attention ? (stale ? "border-warn/60" : "border-accent/40") : "border-line"}`}>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="min-w-0 truncate text-[15px] font-semibold text-ink">{name}</h2>
          {r.general
            ? <span className="shrink-0 rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent">{t("dir.general.note")}</span>
            : <span data-testid={`direction-vis-${r.id}`} className="inline-flex shrink-0 items-center gap-1 rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2">
                {r.visibility === "private" && <Icon name="lock" size={11} />}{t(r.visibility === "private" ? "dir.private" : "dir.open")}
              </span>}
        </div>
        <p className="mt-0.5 truncate text-[12.5px] text-mute">
          {leads ? t(r.leads.length > 1 ? "dir.leads.many" : "dir.leads.one", { names: leads }) : t("dir.leads.none")}
        </p>
      </div>

      <p data-testid={`direction-pending-${r.id}`} className={`text-[13.5px] ${r.needs_attention ? "font-medium text-ink" : "text-mute"}`}>
        {r.needs_attention
          ? <>
              {t(r.pending_approvals === 1 ? "dir.pending.one" : "dir.pending.other", { n: r.pending_approvals })}
              <span className={stale ? "text-warn" : "text-mute"}>{" · "}{t(`dir.oldest.${w.unit}`, { n: w.n })}</span>
            </>
          : t("dir.pending.none")}
      </p>

      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-[12.5px] sm:grid-cols-3">
        <Stat label={t("dir.stat.people")} value={String(r.people)} />
        <Stat label={t("dir.stat.agents")} value={String(r.agents)} />
        <Stat label={t("dir.stat.work")} value={String(r.work_in_progress)} />
        <Stat label={t("dir.stat.spent")} value={fmtUsd(r.spent_month_usd)} />
        {r.trained != null && <Stat label={t("fix8.stat.trained")} value={String(r.trained)} />}
        {r.certified != null && <Stat label={t("dir.stat.certified")} value={String(r.certified)} />}
        {r.utility && r.utility.useful_pct != null && <Stat label={t("dir.stat.useful")} value={`${r.utility.useful_pct} %`} />}
      </dl>

      <div className="mt-auto flex flex-wrap gap-2">
        <Btn kind="primary" data-testid={`direction-enter-${r.id}`} onClick={onEnter}>{t("dir.enter")}</Btn>
        {r.pending_approvals > 0 && <Btn data-testid={`direction-approvals-${r.id}`} onClick={onApprovals}>{t("dir.approvals")}</Btn>}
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
