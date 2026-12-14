"use client";
import { useSearchParams, useRouter } from "next/navigation";
import { useMemo } from "react";
import { useT } from "@/lib/i18n";
import { resolveSection, visibleSections, type SalesSection } from "@/lib/salesLogic";
import type { DeptOffice } from "@/lib/departmentHomeLogic";
import { CasesPanel } from "./CasesPanel";
import { CrmPanel, PricesPanel } from "./PricesCrmPanels";
import { KnowledgePanel, MatrixPanel } from "./KnowledgeMatrixPanels";
import { ForecastPanel, ProfecoPanel, RenewalsPanel, SurveysPanel } from "./ProfecoOpsPanels";

/** «Ventas y servicio»: the tab of «Mi departamento» for sales and customer-service departments. Cases with their SLA
 *  clock, price lists, CRM changes waiting for their owner, the knowledge base, the returns and discount limits, PROFECO,
 *  renewals, forecast and surveys. What each person sees and does is decided by the server; the leader's sections are
 *  only offered to who manages the department. */
export function SalesTab({ office, base }: { office: DeptOffice; base: string }) {
  const { t } = useT();
  const router = useRouter();
  const search = useSearchParams();
  const visible = useMemo(() => visibleSections(office.can_manage), [office.can_manage]);
  const section = resolveSection(search?.get("section"), visible);
  const pick = (s: SalesSection) => router.replace(`${base}?tab=sales&section=${s}`, { scroll: false });
  const o = office.id, lead = office.can_manage;
  return (
    <div data-testid="sv-root">
      <div role="tablist" aria-label={t("sv.sections")} className="wf-hscroll mb-4 flex gap-1.5 overflow-x-auto">
        {visible.map((s) => (
          <button key={s} type="button" role="tab" aria-selected={section === s} data-testid={`sv-tab-${s}`} onClick={() => pick(s)}
            className={`min-h-10 shrink-0 whitespace-nowrap rounded-full border px-3 text-[12.5px] font-medium sm:min-h-8 ${section === s ? "border-accent bg-accent/10 text-accent" : "border-line-strong bg-panel text-ink2 hover:bg-panel2"}`}>
            {t(`sv.sec.${s}`)}
          </button>
        ))}
      </div>
      {section === "cases" && <CasesPanel office={o} canManage={lead} />}
      {section === "prices" && <PricesPanel office={o} canManage={lead} />}
      {section === "crm" && <CrmPanel office={o} canManage={lead} />}
      {section === "kb" && <KnowledgePanel office={o} canManage={lead} />}
      {section === "matrix" && <MatrixPanel office={o} />}
      {section === "profeco" && <ProfecoPanel office={o} />}
      {section === "renewals" && <RenewalsPanel office={o} canManage={lead} />}
      {section === "forecast" && <ForecastPanel office={o} canManage={lead} />}
      {section === "surveys" && <SurveysPanel office={o} />}
    </div>
  );
}
