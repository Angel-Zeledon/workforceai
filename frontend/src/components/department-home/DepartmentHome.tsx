"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import Link from "next/link";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import { orgChartApi } from "@/lib/orgChartApi";
import { deptStartApi } from "@/lib/deptStartApi";
import { leadAction, NO_DELEGATION, type OfficesResponse, type PersonRef } from "@/lib/officesLogic";
import {
  branchOf, branchRoots, canSeeDepartmentHome, chainTo, managedOffices, resolveDeptTab, tabOrSummary, visibleTabs, type DeptTab,
} from "@/lib/departmentHomeLogic";
import { HireWizard } from "../agents/HireWizard";
import { AgentBuilder } from "../agents/AgentBuilder";
import { OfficeAgents } from "../offices/OfficePage";
import { LeadInvite } from "../offices/LeadInvite";
import { OfficesPanel } from "../org/OfficesPanel";
import { HouseRulesPanel } from "../rules/HouseRulesPanel";
import { DeptTemplates } from "../dept/DeptTemplates";
import { FinanceDesk } from "../finance/FinanceDesk";
import { isFinanceDepartment } from "@/lib/finReportLogic";
import { DeptRules } from "../dept/DeptRules";
import { DeptTiers } from "../dept/DeptTiers";
import { DepartmentDrive } from "../dept/DepartmentDrive";
import { btnGhost, btnPrimary } from "../org/shared";
import { PageSkeleton } from "../nav/ui2";
import { SummaryTab } from "./SummaryTab";
import { ActivityTab } from "./ActivityTab";
import { StartTab } from "./StartTab";
import { BudgetTab, SubsTab } from "./BranchTabs";
import { CalendarTab } from "./CalendarTab";
import { OpsTab } from "../opsit/OpsTab";
import { ItTab } from "../opsit/ItTab";
import { WorkTab } from "../bizwork/WorkTab";
import { SalesTab } from "./sales/SalesTab";
import { isSalesDept } from "@/lib/salesLogic";
import { TradesTab } from "./trades/TradesTab";
import { tradeOf, TRADE_TAB_WORDS, type Trade } from "@/lib/tradesLogic";
import { AuthorityPanel, ExpensesPanel, ThreeWayPanel } from "../finance/FinanceP2P";

const menuItem = "block w-full rounded-md px-3 py-2 text-left text-[13px] font-semibold text-ink2 hover:bg-panel2 hover:text-ink";

/** `/departamento` and `/departamento/<id>`: everything about one department in one place. For the leaders of an office and
 *  the direction; the server decides what each one may read and change, the page only presents it. */
export function DepartmentHome({ id }: { id?: string }) {
  return <Suspense fallback={<PageSkeleton />}><Home id={id} /></Suspense>;
}

function Home({ id }: { id?: string }) {
  const { t } = useT();
  const router = useRouter();
  const search = useSearchParams();
  const [data, setData] = useState<OfficesResponse | null>(null);
  const [error, setError] = useState(false);
  const [hire, setHire] = useState(false);
  const [menu, setMenu] = useState(false);
  const [people, setPeople] = useState<PersonRef[]>([]);
  const list = useRef<HTMLDivElement>(null);

  const load = useCallback(() => { setError(false); officesApi.list().then(setData).catch(() => setError(true)); }, []);
  useEffect(load, [load]);
  useEffect(() => {
    orgChartApi.chart().then((c) => {
      const out: PersonRef[] = [];
      const walk = (ds: typeof c.roots) => ds.forEach((d) => { d.members.forEach((m) => m.kind === "person" && out.push({ user_id: m.id, name: m.name })); walk(d.children); });
      walk(c.roots); c.unassigned.forEach((m) => m.kind === "person" && out.push({ user_id: m.id, name: m.name }));
      setPeople(out);
    }).catch(() => setPeople([]));
  }, []);

  // the departments the person is champion of: their own screen of this page, even when they manage nothing
  const [champ, setChamp] = useState<string[] | null>(null);
  useEffect(() => { deptStartApi.myChampion().then((r) => setChamp(r.map((x) => x.office_id))).catch(() => setChamp([])); }, []);

  const admin = !!data?.me.admin;
  const offices = useMemo(() => data?.offices ?? [], [data]);
  const managed = useMemo(() => managedOffices(offices, { admin }), [offices, admin]);
  const champOffices = useMemo(() => offices.filter((x) => !x.general && (champ ?? []).includes(x.id) && !managed.some((m) => m.id === x.id)), [offices, champ, managed]);
  const viewable = useMemo(() => [...managed, ...champOffices], [managed, champOffices]);
  const roots = useMemo(() => branchRoots(viewable), [viewable]);
  const o = id ? viewable.find((x) => x.id === id) : roots[0];
  const base = id ? `/departamento/${encodeURIComponent(id)}` : "/departamento";

  const asked = resolveDeptTab(search.get("tab"));
  const visible = useMemo(() => (o ? visibleTabs({ ...o, champion: (champ ?? []).includes(o.id) }, { admin }) : []), [o, admin, champ]);
  const championOnly = visible.length === 1 && visible[0] === "start" && !!o && !o.can_manage && !admin;
  // «Ventas y servicio»: one more tab, only for sales and customer-service departments (components/department-home/sales)
  const hasSales = !!o && !championOnly && isSalesDept(o.name);
  const salesAsked = hasSales && ["sales", "ventas", "servicio"].includes((search.get("tab") ?? "").toLowerCase());
  // «Tesorería», «Riesgos y auditoría» and «Calidad y EHS»: the same, by the name of the department (components/department-home/trades)
  const trade = !!o && !championOnly ? tradeOf(o.name) : null;
  const tradeAsked = !!trade && TRADE_TAB_WORDS[trade].includes((search.get("tab") ?? "").toLowerCase());
  // «Crear un agente»: the guided builder, for the leaders of the department and the direction (employees use /crear-agente)
  const hasBuild = !!o && !championOnly && (o.can_manage || admin);
  const buildAsked = hasBuild && ["build", "crear", "crear-agente"].includes((search.get("tab") ?? "").toLowerCase());
  const tabs: (DeptTab | "sales" | "build" | Trade)[] = [...visible, ...(hasSales ? ["sales" as const] : []), ...(hasBuild ? ["build" as const] : []), ...(trade ? [trade] : [])];
  const tab: DeptTab | "sales" | "build" | Trade = tradeAsked && trade ? trade : salesAsked ? "sales" : buildAsked ? "build" : tabOrSummary(asked, visible);
  const pick = (k: DeptTab | "sales" | "build" | Trade, focus = false) => {
    router.replace(`${base}?tab=${k}`, { scroll: false });
    if (focus) requestAnimationFrame(() => list.current?.querySelector<HTMLElement>(`[data-tab="${k}"]`)?.focus());
  };
  const onKey = (e: KeyboardEvent) => {
    const n = tabs.length, i = tabs.indexOf(tab);
    const to = e.key === "ArrowRight" ? (i + 1) % n : e.key === "ArrowLeft" ? (i + n - 1) % n : e.key === "Home" ? 0 : e.key === "End" ? n - 1 : -1;
    if (to >= 0) { e.preventDefault(); pick(tabs[to], true); }
  };

  if (error) return <div className="p-6"><p role="alert" className="text-sm font-semibold text-red-600">{t("offices.error.load")} <button type="button" onClick={load} className="underline">{t("org.retry")}</button></p></div>;
  if (!data || champ === null) return <PageSkeleton />;
  const canSee = canSeeDepartmentHome(offices, { admin }) || champOffices.length > 0;
  if (!canSee || !o) {
    // an employee, or a department that is not theirs: a plain message (the server enforces it anyway)
    return (
      <div className="mx-auto max-w-xl px-4 py-12 text-center" data-testid="dept-home-denied">
        <h1 className="font-display text-[18px] font-semibold text-ink">{t("dh.denied.title")}</h1>
        <p className="mt-2 text-[13.5px] text-ink2">{t(canSee ? "dh.denied.other" : "dh.denied.body")}</p>
        <Link href={canSee ? "/departamento" : "/asistente"} className={`${btnPrimary} mt-4`}>{t(canSee ? "dh.denied.mine" : "dh.denied.chat")}</Link>
      </div>
    );
  }

  const name = o.general ? t("offices.general") : o.name;
  const chain = chainTo(offices, o.id).filter((x) => !x.general);
  const branch = branchOf(offices, o.id);
  const managedIds = new Set(managed.map((x) => x.id));
  const deleg = data.delegation ?? NO_DELEGATION;
  const hireAction = leadAction(o, admin, deleg.leads_hire);
  const inviteAction = leadAction(o, admin, deleg.leads_invite);
  const canHire = hireAction === "can";

  const addPerson = () => { setMenu(false); pick("people"); };
  const addAgent = () => { setMenu(false); if (canHire) setHire(true); else pick("agents"); };

  return (
    <div className="flex h-full flex-col overflow-y-auto bg-bg" data-testid="dept-home">
      <div className="border-b border-line bg-panel px-4 pt-3 sm:px-6">
        <nav aria-label={t("dh.crumbs")} data-testid="dept-crumbs" className="flex flex-wrap items-center gap-1 text-[12px] text-mute">
          {admin ? <Link href="/empresa" prefetch={false} className="font-semibold text-accent hover:underline">{t("dh.company")}</Link> : <span>{t("dh.company")}</span>}
          {chain.map((c, i) => (
            <span key={c.id} className="flex items-center gap-1">
              <span aria-hidden>›</span>
              {i < chain.length - 1 && managedIds.has(c.id)
                ? <Link href={`/departamento/${encodeURIComponent(c.id)}`} prefetch={false} className="font-semibold text-accent hover:underline">{c.name}</Link>
                : <span className={i === chain.length - 1 ? "font-semibold text-ink2" : ""}>{c.name}</span>}
            </span>
          ))}
        </nav>
        <div className="mt-1.5 flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0">
            <h1 className="truncate font-display text-[20px] font-semibold leading-tight text-ink sm:text-[22px]" data-testid="dept-name">{name}{o.general && <ConceptHelp id="general" className="ml-2" />}</h1>
            <p className="text-[12.5px] text-mute">{t("offices.leads", { names: o.leads.map((l) => l.name || "?").join(", ") || t("org.noHead") })}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {roots.length > 1 && (
              <label className="flex items-center gap-1.5 text-[12px] font-semibold text-ink2">{t("dh.switch")}
                <select data-testid="dept-switch" value={o.id} onChange={(e) => router.push(`/departamento/${encodeURIComponent(e.target.value)}`)} className="rounded-md border border-line bg-panel px-2 py-1.5 text-[12.5px] font-normal">
                  {roots.map((r) => <option key={r.id} value={r.id}>{r.general ? t("offices.general") : r.name}</option>)}
                </select>
              </label>
            )}
            {!championOnly && <div className="relative">
              <button type="button" data-testid="dept-add" aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu((m) => !m)} className={btnPrimary}>{t("dh.add")}</button>
              {menu && (
                <div role="menu" data-testid="dept-add-menu" className="absolute right-0 z-20 mt-1 grid min-w-[220px] gap-0.5 rounded-[10px] border border-line bg-panel p-1 shadow-pop">
                  <button type="button" role="menuitem" data-testid="dept-add-person" className={menuItem} onClick={addPerson}>{t("dh.add.person")}</button>
                  <button type="button" role="menuitem" data-testid="dept-add-agent" className={menuItem} onClick={addAgent}>{t("dh.add.agent")}</button>
                </div>
              )}
            </div>}
          </div>
        </div>
        <div ref={list} role="tablist" aria-label={t("dh.tabs")} onKeyDown={onKey} className="wf-hscroll mt-3 flex gap-1 overflow-x-auto">
          {tabs.map((k) => (
            <button key={k} type="button" role="tab" id={`dept-tab-${k}`} data-tab={k} data-testid={`dept-tab-${k}`} aria-selected={tab === k} aria-controls={`dept-panel-${k}`} tabIndex={tab === k ? 0 : -1}
              onClick={() => pick(k)} className={`min-h-10 shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-[13px] font-semibold ${tab === k ? "border-accent text-accent" : "border-transparent text-mute hover:text-ink"}`}>{t(`dh.tab.${k}`)}</button>
          ))}
        </div>
      </div>
      <div role="tabpanel" id={`dept-panel-${tab}`} aria-labelledby={`dept-tab-${tab}`} className="mx-auto w-full max-w-5xl flex-1 px-4 py-4 sm:px-6 sm:py-5">
        {tab === "summary" && <SummaryTab office={o} branch={branch} onGo={(k) => pick(k)} />}
        {tab === "calendar" && <CalendarTab office={o} />}
        {tab === "ops" && <OpsTab office={o} />}
        {tab === "it" && <ItTab office={o} />}
        {tab === "work" && <WorkTab office={{ id: o.id, name: name, general: o.general }} branch={branch.map((b) => ({ id: b.id, name: b.general ? t("offices.general") : b.name }))} admin={admin} canManage={o.can_manage || admin} />}
        {tab === "sales" && <SalesTab office={o} base={base} />}
        {tab === "build" && <AgentBuilder officeId={o.id} embedded />}
        {(tab === "treasury" || tab === "compliance" || tab === "quality") && <TradesTab trade={tab} office={o} base={base} people={people} />}
        {tab === "people" && (
          <div className="grid gap-4" data-testid="dept-people">
            <p className="text-[13px] text-mute">{t("dh.people.hint")} <ConceptHelp id="leader" className="ml-1.5" /></p>
            {!admin && <LeadInvite officeId={o.id} action={inviteAction} />}
            <OfficesPanel officeId={o.id} people={people} onChanged={load} />
          </div>
        )}
        {tab === "agents" && (
          <div className="grid gap-3" data-testid="dept-agents">
            <p className="text-[13px] text-mute">{t("dh.agents.hint")} <ConceptHelp id="agent" className="ml-1.5" /></p>
            <OfficeAgents id={o.id} canHire={canHire} onHire={() => setHire(true)} />
          </div>
        )}
        {tab === "folders" && (
          <div className="grid gap-2" data-testid="dept-folders">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-[13px] text-mute">{t("dh.folders.hint")} <ConceptHelp id="office" className="ml-1.5" /></p>
              <Link href={`/d/${encodeURIComponent(o.id)}`} prefetch={false} className={btnGhost}>{t("dh.folders.full")}</Link>
            </div>
            <div className="relative h-[70vh] min-h-[460px] overflow-hidden rounded-xl border border-line bg-panel"><div className="absolute inset-0 overflow-y-auto"><DepartmentDrive officeId={o.id} /></div></div>
            <DeptTemplates officeId={o.id} general={o.general} />
            {isFinanceDepartment(chain.map((c) => c.name))
              && <FinanceDesk officeId={o.id} officeFolder={(o as { folder_path?: string }).folder_path ?? ""} />}
          </div>
        )}
        {tab === "rules" && (
          <div className="grid gap-5" data-testid="dept-rules-tab">
            <section className="grid gap-2" aria-label={t("dh.rules.approvals")}>
              <h2 className="text-[14px] font-semibold text-ink">{t("dh.rules.approvals")} <ConceptHelp id="approval" className="ml-1.5" /></h2>
              <p className="text-[12.5px] text-mute">{t("dh.rules.approvals.hint")}</p>
              {!o.general && <DeptRules officeId={o.id} />}
              {!o.general && <DeptTiers officeId={o.id} />}
            </section>
            <section className="grid gap-2" aria-label={t("dh.rules.house")}>
              <h2 className="text-[14px] font-semibold text-ink">{t("dh.rules.house")}</h2>
              <p className="text-[12.5px] text-mute">{t("dh.rules.house.hint")}</p>
              <HouseRulesPanel scope={o.general ? "company" : "office"} refId={o.general ? "" : o.id} title={name} />
            </section>
          </div>
        )}
        {tab === "budget" && <BudgetTab office={o} branch={branch} onChanged={load} />}
        {tab === "subs" && <SubsTab office={o} branch={branch} onChanged={load} />}
        {tab === "activity" && <ActivityTab office={o} branch={branch} />}
        {tab === "start" && !o.general && <StartTab officeId={o.id} canManage={o.can_manage || admin} />}
        {tab === "authority" && <AuthorityPanel department={name} />}
        {tab === "purchases" && <ThreeWayPanel department={name} />}
        {tab === "expenses" && <ExpensesPanel />}
      </div>
      {hire && <HireWizard officeId={o.id} onClose={() => { setHire(false); load(); }} />}
    </div>
  );
}

