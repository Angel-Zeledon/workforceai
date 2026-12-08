"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { outcomesApi } from "@/lib/outcomesApi";

/**
 * A discreet line above the chat box, only when the company turned on the per-person detail of the use of the agents
 * (Administración, with its declared legal basis): the employee is told their use is seen with their name. Nothing
 * is shown otherwise. Server: GET /settings/usage-detail.
 */
export function UsageNotice() {
  const { t } = useT();
  const [on, setOn] = useState(false);
  useEffect(() => { outcomesApi.usageDetail().then((d) => setOn(d.enabled === true)).catch(() => setOn(false)); }, []);
  if (!on) return null;
  return <p data-testid="usage-notice" role="note" className="mb-1.5 text-[11.5px] text-mute">{t("outcome.employeeNotice")}</p>;
}
