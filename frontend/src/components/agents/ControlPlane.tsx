"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { useConnections } from "@/lib/connections/store";
import { go } from "@/lib/navBridge";
import { gov } from "../admin/governanceApi";
import { usd } from "../admin/AdminParts";
import { AgentPauseToggle } from "../agent/AgentPauseToggle";
import { useBootConnections } from "../security/ControlsChrome";
import { lastActivityByAgent, monthSpendByAgent, orgSwitchStatus, relativeAge } from "@/lib/controlPlaneLogic";

/** Data of the "Plano de control": the last activity of each agent (from its tasks) and the spend of the month (from the
 *  governance report; when the person may not read it, nothing is shown). */
export function useControlPlane() {
  const tasks = useStore((s) => s.tasks);
  const [spend, setSpend] = useState<Record<string, number>>({});
  useEffect(() => {
    let live = true;
    gov.overview().then((o) => { if (live) setSpend(monthSpendByAgent(o.agents)); }).catch(() => { /* not allowed or offline: no spend column */ });
    return () => { live = false; };
  }, []);
  const last = useMemo(() => lastActivityByAgent(Object.values(tasks)), [tasks]);
  return { last, spend };
}

/** One line above the list: the organization's emergency brake. */
export function ControlPlaneHeader() {
  const { t } = useT();
  useBootConnections();
  const controls = useConnections((s) => s.controls);
  const status = orgSwitchStatus(controls);
  if (status === "unknown") return null;
  const stopped = status !== "on";
  return (
    <div data-testid="cp-header" data-status={status} role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[10px] border border-line px-3 py-2 text-[12.5px]">
      <span aria-hidden className={`h-2 w-2 shrink-0 rounded-full ${stopped ? "bg-err" : "bg-ok"}`} />
      <span className={`min-w-0 flex-1 basis-60 ${stopped ? "font-semibold text-err" : "text-ink2"}`}>{t(`cp.org.${status}`)}</span>
      <button type="button" onClick={() => go("/settings?s=security")} className="min-h-9 text-[12px] font-semibold text-accent hover:underline sm:min-h-0">{t("ctl.banner.open")}</button>
    </div>
  );
}

/** Autonomy, last activity, spend of the month and the pause switch of one agent. The office and the state are in the row. */
export function ControlPlaneRow({ id, autonomy, last, spend }: { id: string; autonomy?: string; last?: number; spend?: number }) {
  const { t } = useT();
  const age = last ? relativeAge(last, Date.now()) : null;
  return (
    <div data-testid={`cp-row-${id}`} className="flex w-full flex-wrap items-center gap-x-4 gap-y-1.5 text-[12px] text-mute">
      {autonomy && <span data-testid={`cp-autonomy-${id}`}>{t("cp.autonomy")}: <span className="text-ink2">{t(`autonomy.${autonomy}`)}</span></span>}
      <span data-testid={`cp-last-${id}`}>{t("cp.last")}: <span className="text-ink2">{age ? t(age.key, { n: age.n ?? 0 }) : t("cp.none")}</span></span>
      {spend !== undefined && <span data-testid={`cp-spend-${id}`}>{t("cp.spend")}: <span className="text-ink2">{usd(spend)}</span></span>}
      <span className="ml-auto"><AgentPauseToggle id={id} /></span>
    </div>
  );
}
