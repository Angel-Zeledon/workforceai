"use client";
import { useMemo } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { useCurrentOfficeStore } from "@/lib/currentOffice";
import { OutputSources } from "../evidence/OutputSources";
import { AnswerEvidence } from "../answer/AnswerEvidence";
import { PlainTraceLink } from "../answer/PlainTrace";
import type { ChatMessage } from "@/lib/types";
import type { EntryAgent } from "@/lib/entryLogic";

/**
 * Under every answer: who answered and from which department, what it read (sources) and the way to the trace of the
 * work. Traceability is the promise of the product, so it is one click from each answer.
 */
export function AnswerFoot({ agentId, m, roster, pin, onTeach }: {
  agentId: string; m: ChatMessage; roster: EntryAgent[];
  /** «Hazlo siempre así» on a finished piece of work */
  onTeach?: () => void;
  /** the pin toggle of an employee with several agents (undefined: one agent, nothing to pin) */
  pin?: { pinned: boolean; first: string; onToggle: () => void };
}) {
  const { t } = useT();
  const agent = useStore((s) => s.agents[agentId]);
  const tasks = useStore((s) => s.tasks);
  const bases = useCurrentOfficeStore((s) => s.bases);
  const offices = useCurrentOfficeStore((s) => s.offices);
  const entry = roster.find((a) => a.id === agentId);
  const who = (entry?.name || agent?.name || "").split(" ")[0];
  const department = entry?.department || (offices ?? []).find((o) => o.id === bases[agentId])?.name || "";
  const request = m.request_id ?? "";
  const outputs = useMemo(
    () => Object.values(tasks).filter((x) => x.output && request && x.request_id === request).map((x) => x.output!),
    [tasks, request],
  );
  const withSources = outputs.filter((o) => (o.sources ?? []).length > 0 || o.no_sources || (o.reviewed_by ?? []).length > 0);
  if (!who) return null;
  return (
    <div data-testid="simple-answered" data-agent={agentId} className="space-y-1 text-[11px] text-mute">
      <p className="flex flex-wrap items-center gap-x-2">
        <span data-testid="simple-answered-by">{department ? t("chat.answeredBy", { agent: who, department }) : t("chat.answeredByNoDept", { agent: who })}</span>
        {pin && (
          <button type="button" data-testid="simple-pin" aria-pressed={pin.pinned} onClick={pin.onToggle}
            className={`font-medium underline-offset-2 hover:underline ${pin.pinned ? "text-accent" : "text-ink2"}`}>
            {pin.pinned ? t("oneentry.unpin", { name: pin.first }) : t("oneentry.pin", { name: pin.first })}
          </button>
        )}
        {request ? (
          <PlainTraceLink requestId={request} label={t("chat.trace")} fullHref={`/trazas?id=${encodeURIComponent(request)}`} testId="simple-trace" />
        ) : (
          <Link href="/trazas" prefetch={false} data-testid="simple-trace" title={t("chat.trace.title")}
            className="font-medium text-accent underline-offset-2 hover:underline">{t("chat.trace")}</Link>
        )}
        {onTeach && <button type="button" onClick={onTeach} data-testid="simple-teach-open" className="font-medium text-accent underline-offset-2 hover:underline">{t("simple.teach.cta")}</button>}
      </p>
      {withSources.map((o, i) => <OutputSources key={i} output={o} />)}
      {outputs.filter((o) => o.signals || (o.citations ?? []).length > 0).map((o, i) => <AnswerEvidence key={`ev-${i}`} output={o} />)}
    </div>
  );
}
