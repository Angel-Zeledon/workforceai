"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import type { OfficesResponse } from "@/lib/officesLogic";
import { workSections, type WorkSection } from "@/lib/bizworkLogic";
import { ErrorNote } from "../ui/ErrorNote";
import { PageSkeleton } from "../nav/ui2";
import { AgreementsPanel } from "./AgreementsPanel";
import { AiRegisterPanel, CommentsPanel } from "./AiPanels";
import { BoardPackPanel } from "./BoardPackPanel";
import { BudgetPanel } from "./BudgetPanel";
import { ClaimsPanel } from "./ClaimsPanel";
import { EditorialPanel } from "./EditorialPanel";
import { OkrPanel } from "./OkrPanel";
import { PortfolioPanel } from "./PortfolioPanel";
import { VoicePanel } from "./VoicePanel";
import { ClosePanel, FpaPanel } from "../deptops/FinancePanels";
import { ContractsPanel, QuotesPanel, SpendPanel, SuppliersPanel } from "../deptops/ProcurementPanels";
import { BandsPanel, HrAccessPanel, Nom035Panel, PldPanel, RepsePanel } from "../deptops/HrLegalOpsPanels";

interface Props { office: { id: string; name: string; general: boolean }; branch: { id: string; name: string }[]; admin: boolean; canManage: boolean }

/** «Trabajo» of a department: the tools of its area, one at a time. Marketing and Comunicación get the content tools
 *  (editorial calendar, approved claims, brand voice, AI register, comments); Dirección and PMO the management ones
 *  (objectives, portfolio, agreements, board material, budget); any other department agreements, objectives and budget. */
export function WorkTab({ office, branch, admin, canManage }: Props) {
  const { t } = useT();
  const sections = useMemo(() => workSections(office.name, office.general), [office.name, office.general]);
  const [sel, setSel] = useState<WorkSection>(sections[0]);
  useEffect(() => { setSel(sections[0]); }, [sections]);
  const current = sections.includes(sel) ? sel : sections[0];
  return (
    <div className="grid gap-4" data-testid="dept-work">
      <div role="tablist" aria-label={t("bz.sections")} className="flex flex-wrap gap-1.5">
        {sections.map((s) => (
          <button key={s} type="button" role="tab" aria-selected={current === s} data-testid={`bz-sec-${s}`} onClick={() => setSel(s)}
            className={`min-h-9 rounded-full border px-3 text-[12.5px] font-medium transition ${current === s ? "border-accent bg-accent-soft text-accent" : "border-line bg-panel text-ink2 hover:bg-panel2"}`}>{t(`bz.sec.${s}`)}</button>
        ))}
      </div>
      <Section section={current} office={office} branch={branch} admin={admin} canManage={canManage} />
    </div>
  );
}

function Section({ section, office, branch, admin, canManage }: Props & { section: WorkSection }) {
  const id = office.general ? "" : office.id;
  switch (section) {
    case "claims": return <ClaimsPanel officeId={id} />;
    case "voice": return <VoicePanel officeId={id} />;
    case "editorial": return <EditorialPanel officeId={id} />;
    case "ai": return <AiRegisterPanel canConfigure={admin} />;
    case "comments": return <CommentsPanel />;
    case "agreements": return <AgreementsPanel officeId={id} />;
    case "okr": return <OkrPanel officeId={id} company={office.general} />;
    case "portfolio": return <PortfolioPanel />;
    case "board": return <BoardPackPanel />;
    case "close": return <ClosePanel officeId={office.id} />;
    case "fpa": return <FpaPanel officeId={office.id} />;
    case "suppliers": return <SuppliersPanel officeId={office.id} />;
    case "contracts": return <ContractsPanel officeId={office.id} />;
    case "quotes": return <QuotesPanel officeId={office.id} />;
    case "spend": return <SpendPanel officeId={office.id} />;
    case "bands": return <BandsPanel />;
    case "nom035": return <Nom035Panel />;
    case "hraccess": return <HrAccessPanel />;
    case "pld": return <PldPanel />;
    case "repse": return <RepsePanel />;
    case "budget": return <BudgetPanel officeId={office.id} officeName={office.name} branch={branch} consolidate={canManage && branch.length > 1} />;
  }
}

/** The same panels inside «Empresa» (direction): objectives, portfolio, board material and the budget consolidation. */
export function CompanyWork({ section }: { section: "okr" | "portfolio" | "board" | "capture" }) {
  const { t } = useT();
  const [data, setData] = useState<OfficesResponse | null>(null);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => { officesApi.list().then(setData).catch(setErr); }, []);
  const pad = "mx-auto max-w-5xl p-4 sm:p-6";
  if (section === "okr") return <div className={pad}><OkrPanel officeId="" company /></div>;
  if (section === "portfolio") return <div className={pad}><PortfolioPanel /></div>;
  if (section === "board") return <div className={pad}><BoardPackPanel /></div>;
  if (err) return <div className={pad}><ErrorNote err={err} context={{ fallbackKey: "co.err.load" }} /></div>;
  if (!data) return <PageSkeleton />;
  const general = data.offices.find((o) => o.general);
  const branch = data.offices.filter((o) => !o.general).map((o) => ({ id: o.id, name: o.name }));
  return (
    <div className={pad}>
      <p className="mb-3 text-[12.5px] text-mute">{t("bz.co.company")}</p>
      <BudgetPanel officeId={general?.id ?? ""} officeName={general?.name ?? t("offices.general")} branch={branch} consolidate />
    </div>
  );
}
