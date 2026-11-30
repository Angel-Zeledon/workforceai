"use client";
import { useT } from "@/lib/i18n";
import { historyLine, recipientHistoryOf } from "@/lib/approvalEvidenceLogic";
import type { Approval } from "@/lib/types";

/** Evidence on an approval of an outgoing message: what the person already approved to each address, or a caution
 *  when it is the first time. Computed by the server; nothing is shown for approvals that write to nobody. */
export function RecipientHistory({ a, className = "" }: { a: Pick<Approval, "id" | "context">; className?: string }) {
  const { t } = useT();
  const h = recipientHistoryOf(a.context);
  if (h.length === 0) return null;
  const now = Date.now();
  return (
    <ul aria-label={t("appr.hist.title")} data-testid={`approval-history-${a.id}`} className={`mt-1.5 space-y-1 ${className}`}>
      {h.map((e) => {
        const l = historyLine(e, now);
        const ago = l.ago ? t("appr.hist.ago", { when: t(l.ago.key, l.ago.vars) }) : "";
        const caution = l.tone === "new";
        return (
          <li key={e.address} data-tone={l.tone}
            className={`rounded-md px-2 py-1.5 text-[11px] leading-snug ${caution ? "border border-amber-300 bg-amber-50 font-semibold text-amber-800" : "bg-panel text-ink2"}`}>
            {t(l.key, { ...l.vars, ago })}
          </li>
        );
      })}
    </ul>
  );
}
