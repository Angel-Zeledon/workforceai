"use client";
import type { StructuredOutput } from "@/lib/types";
import { AnswerSources } from "./AnswerSources";
import { ReviewSignals } from "./ReviewSignals";
import { PlainTraceLink } from "./PlainTrace";

/**
 * Everything a person needs to trust an answer, in one drop-in block: the review of its figures, where each cited figure
 * sits in its file (click to open it highlighted) and the «Qué hizo» link. The chat and the deliverable screens only place
 * this under the answer; they do not need to know how it works.
 */
export function AnswerEvidence({ output, requestId, agentName }: { output: StructuredOutput; requestId?: string; agentName?: (id: string) => string }) {
  const claims = (output.citations ?? []).map((c) => ({ value: c.value, label: c.label, status: c.status, reason: c.reason, source: c.source }));
  return (
    <div data-testid="answer-evidence">
      <ReviewSignals signals={output.signals} />
      <AnswerSources claims={claims} />
      {requestId ? <div className="mt-1.5"><PlainTraceLink requestId={requestId} agentName={agentName} /></div> : null}
    </div>
  );
}
