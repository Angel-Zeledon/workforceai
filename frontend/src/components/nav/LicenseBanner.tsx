"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useT } from "@/lib/i18n";
import { licenseApi, type LicenseBrief } from "@/lib/licenseApi";
import { useViewer } from "../connections/shared";

/** On-premise only: a thin notice when the license is about to end, in grace, or the product is read-only. Hosted never shows it. */
export function LicenseBanner() {
  const { t } = useT();
  const router = useRouter();
  const { isAdmin } = useViewer();
  const [b, setB] = useState<LicenseBrief | null>(null);
  useEffect(() => { licenseApi.brief().then(setB).catch(() => setB(null)); }, []);
  if (!b || !b.warn) return null;
  const text = b.read_only ? t("license.banner.readOnly") : b.state === "grace" ? t("license.banner.grace") : t("license.banner.expiring", { n: Math.max(0, b.days_left) });
  return (
    <div role={b.read_only ? "alert" : "status"} data-testid="license-banner" data-state={b.state}
      className={`flex flex-wrap items-center justify-center gap-3 px-3 py-1.5 text-[12.5px] font-medium ${b.read_only ? "bg-err/10 text-err" : "bg-warn/10 text-warn"}`}>
      <span>{text}</span>
      {isAdmin && <button type="button" onClick={() => router.push("/settings?s=license")} className="underline underline-offset-2">{t("license.banner.open")}</button>}
    </div>
  );
}
