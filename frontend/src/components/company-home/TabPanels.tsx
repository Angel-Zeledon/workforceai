"use client";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useT } from "@/lib/i18n";
import { go } from "@/lib/navBridge";
import { directionApi } from "@/lib/directionApi";
import { useCurrentOffice } from "@/lib/currentOffice";
import { ALL_OFFICES } from "@/lib/currentOfficeLogic";
import { enterHref, hasTree, type DirectionRow } from "@/lib/directionLogic";
import { companyHref, resolveSection, traceHref, TAB_SECTIONS, type CompanyTab } from "@/lib/companyHomeLogic";
import { useConnections } from "@/lib/connections/store";
import { useSession } from "@/lib/session";
import { Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";
import { PageSkeleton } from "../nav/ui2";
import { PageModeCtx } from "../nav/pageMode";
import { useBootConnections } from "../security/ControlsChrome";
import { AdoptionTab } from "../direction/AdoptionTab";
import { OutcomesPanel } from "../direction/OutcomesPanel";
import { PilotsPanel } from "../direction/PilotsPanel";
import { RolloutPanel } from "../direction/RolloutPanel";
import { AccessReviewPanel } from "../direction/AccessReviewPanel";
import { AnnualBudgetPanel } from "../direction/AnnualBudgetPanel";
import { ChargebackPanel } from "../direction/ChargebackPanel";
import { ApprovalSlaPanel } from "../direction/ApprovalSlaPanel";
import { SloPanel } from "../direction/SloPanel";
import { TracesPanel } from "../direction/TracesPanel";
import { DirectionTree } from "../direction/DirectionTree";
import { AdminAudit } from "../admin/AdminAudit";
import { AdminFinControls } from "../admin/AdminFinControls";
import { AuditorPackPanel, AuthorityPanel, ExpensesPanel, ThreeWayPanel } from "../finance/FinanceP2P";
import { AiModelPage } from "../admin/AiModelPage";
import { AdminMembers } from "../admin/AdminMembers";
import { AdminNotifyQueue } from "../admin/AdminNotifyQueue";
import { AdminPolicies } from "../admin/AdminPolicies";
import { AdminReports } from "../admin/AdminReports";
import { AdminRetention } from "../admin/AdminRetention";
import { AdminSpend } from "../admin/AdminSpend";
import { ApiAccess } from "../settings/ApiAccess";
import { ChannelsSettings } from "../settings/ChannelsSettings";
import { ContractPanel } from "../settings/ContractPanel";
import { DataProtectionSettings } from "../settings/DataProtectionSettings";
import { IdentitySettings } from "../settings/IdentitySettings";
import { AdminRedTeam } from "../admin/AdminRedTeam";
import { WriteAllowances } from "../security/WriteAllowances";
import { officesApi } from "@/lib/officesApi";
import { ConnectionsView } from "../connections/ConnectionsView";
import { KillSwitchDialog } from "../security/KillSwitchDialog";
import { CompanyWork } from "../bizwork/WorkTab";

/** Pills to move between the sections of a tab; the address (?s=) keeps the choice so a link opens the same place. */
function SectionNav({ tab, section }: { tab: CompanyTab; section: string }) {
  const { t } = useT();
  const router = useRouter();
  const params = useSearchParams();
  const extra: Record<string, string> = {};
  const dept = params.get("dept");
  if (dept) extra.dept = dept;
  return (
    <div role="tablist" aria-label={t("co.sec.label")} className="flex flex-wrap gap-1.5 px-4 pt-4 sm:px-6">
      {TAB_SECTIONS[tab].map((id) => (
        <button key={id} type="button" role="tab" aria-selected={section === id} data-testid={`company-section-${id}`}
          onClick={() => router.push(companyHref(tab, id, id === "sessions" ? extra : undefined))}
          className={`min-h-9 rounded-full border px-3 text-[12.5px] font-medium transition ${section === id ? "border-accent bg-accent-soft text-accent" : "border-line bg-panel text-ink2 hover:bg-panel2"}`}>
          {t(`co.sec.${id}`)}
        </button>
      ))}
    </div>
  );
}

/** The panels that come from the admin console and settings were written for a padded column: give them one. */
const Pad = ({ children }: { children: ReactNode }) => <div className="mx-auto max-w-5xl p-4 sm:p-6">{children}</div>;

/** Departamentos: the tree of departments (leader, people, agents, spent, what waits), each with its way to the trace. */
export function DepartmentsTab({ rows, err, onReload, canTrace }: { rows: DirectionRow[] | null; err: unknown; onReload: () => void; canTrace: boolean }) {
  const { choose } = useCurrentOffice();
  const { t } = useT();
  const enter = (r: DirectionRow) => { choose(r.general ? ALL_OFFICES : r.id); go(enterHref(r)); };
  const trace = (r: DirectionRow) => go(traceHref(r.general ? undefined : r.name));
  return (
    <div className="mx-auto max-w-5xl space-y-3 px-4 py-4 sm:px-6">
      {err != null && <ErrorNote err={err} onRetry={onReload} context={{ fallbackKey: "co.err.load" }} />}
      {!rows && err == null && <Loading rows={4} />}
      {rows && <DirectionTree rows={rows} onEnter={enter} onChanged={onReload} onTrace={canTrace ? trace : undefined} />}
      {rows && !hasTree(rows) && rows.length === 0 && <p className="text-[13px] text-mute">{t("dir.summary.calm")}</p>}
    </div>
  );
}

function Results({ section }: { section: string }) {
  if (section === "okr" || section === "portfolio" || section === "board") return <CompanyWork section={section} />;
  return section === "adoption" ? <AdoptionTab /> : section === "reports" ? <Pad><AdminReports /></Pad> : <OutcomesPanel />;
}

function Budget({ section }: { section: string }) {
  switch (section) {
    case "capture": return <CompanyWork section="capture" />;
    case "chargeback": return <ChargebackPanel />;
    case "sla": return <ApprovalSlaPanel />;
    case "spend": return <Pad><AdminSpend /></Pad>;
    case "contract": return <Pad><ContractPanel /></Pad>;
    case "controls": return <Pad><AdminFinControls /></Pad>;
    case "authority": return <Pad><AuthorityPanel /></Pad>;
    case "p2p": return <Pad><ThreeWayPanel /></Pad>;
    case "expenses": return <Pad><ExpensesPanel /></Pad>;
    case "pack": return <Pad><AuditorPackPanel /></Pad>;
    default: return <AnnualBudgetPanel />;
  }
}

function Traces({ section, dept }: { section: string; dept: string | null }) {
  if (section === "audit") return <Pad><AdminAudit /></Pad>;
  if (section === "retention") return <Pad><AdminRetention /></Pad>;
  return <TracesPanel scopes={["all", "branch", "mine"]} dept={dept} />;
}

function Platform({ section, toFirst }: { section: string; toFirst: () => void }) {
  useBootConnections();
  const loaded = useConnections((s) => s.loaded);
  const status = useSession((s) => s.status);
  const noSession = status === "disabled"; // the open demo has no accounts
  switch (section) {
    case "model": return <Pad><AiModelPage /></Pad>;
    case "members": return <Pad>{noSession ? null : <AdminMembers />}</Pad>;
    case "connections": return loaded ? <div className="h-[75vh] min-h-[480px] overflow-hidden"><ConnectionsView /></div> : <PageSkeleton />;
    case "protection": return <Pad><DataProtectionSettings /></Pad>;
    case "slo": return <SloPanel />;
    case "kill": return <Pad><KillSwitchDialog onClose={toFirst} /></Pad>;
    case "channels": return <Pad><ChannelsSettings /></Pad>;
    case "api": return <Pad><ApiAccess /></Pad>;
    case "policies": return <Pad><AdminPolicies /></Pad>;
    case "queue": return <Pad><AdminNotifyQueue /></Pad>;
    case "redteam": return <Pad><AdminRedTeam /></Pad>;
    default: return noSession ? null : <Pad><IdentitySettings /></Pad>;
  }
}

/** «Revisiones»: who has access to what, which changes may run without approval, and the security tests of the agents. */
function Reviews({ section }: { section: string }) {
  if (section === "allowances") return <Pad><AllowancesSection /></Pad>;
  if (section === "redteam") return <Pad><AdminRedTeam /></Pad>;
  return <AccessReviewPanel />;
}

/** The departments are read from the offices list (what compliance may read), not from the direction's panel. */
function AllowancesSection() {
  const { t } = useT();
  const [depts, setDepts] = useState<{ id: string; name: string }[] | null>(null);
  useEffect(() => {
    officesApi.list().then((r) => setDepts(r.offices.map((o) => ({ id: o.id, name: o.general ? t("offices.general") : o.path || o.name })))).catch(() => setDepts([]));
  }, [t]);
  return depts ? <WriteAllowances departments={depts} /> : <Loading rows={3} />;
}

/** One tab of Empresa: reuses the existing panel of each section instead of rewriting it. */
export function TabBody({ tab, rows, err, onReload, canTrace }: { tab: CompanyTab; rows: DirectionRow[] | null; err: unknown; onReload: () => void; canTrace: boolean }) {
  const params = useSearchParams();
  const router = useRouter();
  const section = resolveSection(tab, params.get("s"));
  const [focusPilot, setFocusPilot] = useState("");
  useEffect(() => { setFocusPilot(params.get("pilot") ?? ""); }, [params]);
  const back = useCallback(() => router.push(companyHref(tab, TAB_SECTIONS[tab][0])), [router, tab]);
  const body = (() => {
    switch (tab) {
      case "departments": return <DepartmentsTab rows={rows} err={err} onReload={onReload} canTrace={canTrace} />;
      case "results": return <Results section={section ?? ""} />;
      case "rollout": return <RolloutPanel />;
      case "pilots": return <PilotsPanel focus={focusPilot} />;
      case "reviews": return <Reviews section={section ?? ""} />;
      case "budget": return <Budget section={section ?? ""} />;
      case "traces": return <Traces section={section ?? ""} dept={params.get("dept")} />;
      case "platform": return <Platform section={section ?? ""} toFirst={back} />;
    }
  })();
  return (
    <PageModeCtx.Provider value={{ back }}>
      {section && <SectionNav tab={tab} section={section} />}
      <div data-testid={`company-panel-${tab}`}>{body}</div>
    </PageModeCtx.Provider>
  );
}

/** Loads the departments (what the business direction sees; the server refuses anyone else). */
export function useCompanyRows(enabled: boolean) {
  const [rows, setRows] = useState<DirectionRow[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const load = useCallback(async () => {
    if (!enabled) return;
    try { setRows((await directionApi.list()).departments); setErr(null); } catch (e) { setErr(e); }
  }, [enabled]);
  useEffect(() => { void load(); }, [load]);
  return { rows, err, reload: load };
}
