"use client";
import Link from "next/link";
import { useT } from "@/lib/i18n";

/** The way into «Jurídico y RR. HH.» from «Mi departamento» (Legal, RR. HH.) and from «Empresa» (compliance). */
export function HrLegalLink({ testid }: { testid: string }) {
  const { t } = useT();
  return (
    <div data-testid={testid} className="flex flex-wrap items-center gap-3 rounded-[10px] border border-line bg-panel px-3.5 py-3">
      <div className="min-w-0 flex-1 basis-56">
        <p className="text-[13.5px] font-semibold text-ink">{t("hl.link.title")}</p>
        <p className="text-[12px] text-mute">{t("hl.link.hint")}</p>
      </div>
      <Link href="/juridico-rrhh" prefetch={false} className="min-h-9 rounded-md border border-line-strong bg-panel px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-panel2">{t("hl.link.open")}</Link>
    </div>
  );
}
