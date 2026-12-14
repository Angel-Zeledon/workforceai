"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { FinanceReportPanel } from "./FinanceReportPanel";
import { ReconReview } from "./ReconReview";
import { BankMappings } from "./BankMappings";
import { FinanceWatch } from "./FinanceWatch";

/** «Finanzas» of a finance-type department (Mi departamento › Carpetas): the files they already have, the suggestions waiting
 * for a person, the remembered bank columns and the watched folder. Self-contained: it needs only the department. */
export function FinanceDesk({ officeId, officeFolder }: { officeId: string; officeFolder: string }) {
  const { t } = useT();
  const [openId, setOpenId] = useState<string | undefined>();
  const [stamp, setStamp] = useState(0);
  return (
    <div className="grid gap-4" data-testid="finance-desk">
      <h2 className="text-[14px] font-semibold text-ink">{t("findesk.title")}</h2>
      <p className="-mt-2 text-[12.5px] text-mute">{t("findesk.hint")}</p>
      <FinanceReportPanel officeId={officeId} onSaved={(id) => { setOpenId(id); setStamp((n) => n + 1); }} />
      <ReconReview key={stamp} officeId={officeId} openId={openId} />
      <BankMappings officeId={officeId} />
      <FinanceWatch officeId={officeId} officeFolder={officeFolder} />
    </div>
  );
}
