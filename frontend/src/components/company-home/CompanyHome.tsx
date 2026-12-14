"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useT } from "@/lib/i18n";
import { showArea } from "@/lib/functionsLogic";
import { useMyFunctions } from "@/lib/useMyFunctions";
import { companyHref, heldFunctions, resolveTab, traceHref, visibleTabs, COMPANY_TABS } from "@/lib/companyHomeLogic";
import { PageHeader, PageSkeleton, EmptyState } from "../nav/ui2";
import { Btn } from "../ui";
import { CompanySideCard } from "./SideCard";
import { HrLegalLink } from "../hrlegal/HrLegalLink";
import { TabBody, useCompanyRows } from "./TabPanels";

function Inner() {
  const { t } = useT();
  const router = useRouter();
  const params = useSearchParams();
  const held = useMyFunctions();
  const tabs = visibleTabs(held, showArea);
  const tab = resolveTab(params.get("tab"), held, showArea);
  const canTrace = tabs.includes("traces");
  const { rows, err, reload } = useCompanyRows(tabs.includes("departments"));

  const names = heldFunctions(held).map((f) => t(`func.${f}`)).join(", ");
  const description = held === null ? t("co.desc.all") : names ? t("co.desc.held", { names }) : t("co.desc.none");

  return (
    <div data-testid="company-home" className="flex h-full flex-col overflow-y-auto bg-bg">
      <PageHeader testid="company-header" title={t("co.title")} help="direction" description={description}
        actions={canTrace ? <Btn data-testid="company-trace-cta" onClick={() => router.push(traceHref())}>{t("co.trace.cta")}</Btn> : undefined} />
      {canTrace && <p data-testid="company-trace-hint" className="border-b border-line bg-accent-soft px-4 py-2 text-[12.5px] text-ink2 sm:px-6">{t("co.trace.hint")} <ConceptHelp id="trace" className="ml-1.5" /></p>}
      {tab === null ? (
        <div className="p-6"><EmptyState icon="shield" title={t("co.empty.title")} body={t("co.empty.body")} /></div>
      ) : (
        <>
          <div role="tablist" aria-label={t("co.tabs.label")} className="flex shrink-0 gap-1 overflow-x-auto border-b border-line bg-panel px-4 sm:px-6">
            {COMPANY_TABS.filter((k) => tabs.includes(k)).map((k) => (
              <button key={k} type="button" role="tab" aria-selected={tab === k} data-testid={`company-tab-${k}`}
                onClick={() => router.push(companyHref(k))}
                className={`min-h-11 whitespace-nowrap border-b-2 px-3 text-[13.5px] font-medium transition ${tab === k ? "border-accent text-accent" : "border-transparent text-ink2 hover:text-ink"}`}>
                {t(`co.tab.${k}`)}
              </button>
            ))}
          </div>
          <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_320px] lg:pr-6">
            <div role="tabpanel" className="min-w-0"><TabBody tab={tab} rows={rows} err={err} onReload={() => void reload()} canTrace={canTrace} /></div>
            <div className="space-y-3 px-4 pb-6 pt-4 lg:px-0">
              <CompanySideCard rows={rows} canTrace={canTrace} />
              {heldFunctions(held).includes("compliance") && <HrLegalLink testid="company-hrlegal-link" />}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

/** «Empresa»: the one place of the direction. Tabs by function (deep links with ?tab= and ?s=), reusing the panels of
 *  the old direction panel, the administration console and the compliance screens. */
export function CompanyHome() {
  return <Suspense fallback={<PageSkeleton />}><Inner /></Suspense>;
}
