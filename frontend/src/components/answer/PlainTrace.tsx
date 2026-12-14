"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { fetchPlainTrace } from "@/lib/answerSourcesApi";
import { figuresLine, hasTechnical, stepText, waitedText, type PlainStep, type PlainTraceData } from "@/lib/answerSourcesLogic";
import { Modal } from "../templates/Modal";

/** «Qué hizo»: the numbered steps of a request in plain language, the technical detail folded away. */
export function PlainTraceView({ trace, agentName = (id) => id, testId = "plain-trace" }: { trace: PlainTraceData; agentName?: (id: string) => string; testId?: string }) {
  const { t } = useT();
  return (
    <div data-testid={testId} className="space-y-2 text-sm">
      {trace.partial && <p className="rounded-md border border-line bg-panel2 p-2 text-xs text-mute">{t("plainTrace.partial")}</p>}
      {trace.steps.length === 0 && <p className="text-mute">{t("plainTrace.empty")}</p>}
      <ol className="space-y-1.5">
        {trace.steps.map((s) => <StepRow key={s.n} s={s} agentName={agentName} />)}
      </ol>
    </div>
  );
}

function StepRow({ s, agentName }: { s: PlainStep; agentName: (id: string) => string }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const txt = stepText(s, agentName);
  const fig = s.kind === "answer" ? figuresLine(s) : null;
  const waited = waitedText(s.waited_ms);
  const tech = s.technical;
  return (
    <li data-testid="plain-step" data-kind={s.kind} className="flex gap-2">
      <span className="mt-px flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-line bg-panel2 text-[11px] font-semibold text-ink2">{s.n}</span>
      <div className="min-w-0 flex-1">
        <div className={s.kind === "blocked" || s.kind === "failed" ? "text-ink" : "text-ink"}>
          {t(txt.key, txt.params)}
          {waited && <span className="text-mute"> · {t(waited.unit === "min" ? "plainTrace.waitedMin" : "plainTrace.waitedH", { n: waited.n })}</span>}
        </div>
        {s.origin === "agent" && <div className="text-[11px] text-mute">{t("plainTrace.agentDeclared")}</div>}
        {fig && <div className="text-[11px] text-mute">{t("reviewSignals.summary", fig)}</div>}
        <div className="text-[11px] text-mute">{fmtDateTime(s.at)}</div>
        {hasTechnical(s) && tech && (
          <div className="mt-0.5">
            <button type="button" data-testid="plain-step-technical" aria-expanded={open} onClick={() => setOpen(!open)} className="text-[11px] text-brand underline-offset-2 hover:underline">
              {open ? t("plainTrace.technicalHide") : t("plainTrace.technical")}
            </button>
            {open && (
              <ul className="mt-0.5 space-y-0.5 rounded-md bg-panel2 p-2 text-[11px] text-ink2">
                {(tech.tool || tech.action) && <li>{t("plainTrace.tech.tool", { tool: tech.tool ?? "", action: tech.action ?? "" })}</li>}
                {tech.risk && <li>{t("plainTrace.tech.risk", { risk: tech.risk })}</li>}
                {tech.model && <li>{t("plainTrace.tech.model", { model: tech.model })}</li>}
                {(tech.input_tokens || tech.output_tokens) ? <li>{t("plainTrace.tech.tokens", { input: tech.input_tokens ?? 0, output: tech.output_tokens ?? 0 })}</li> : null}
                {tech.cost_usd ? <li>{t("plainTrace.tech.cost", { cost: `US$ ${tech.cost_usd.toFixed(4)}` })}</li> : null}
                {tech.latency_ms ? <li>{t("plainTrace.tech.latency", { ms: tech.latency_ms })}</li> : null}
              </ul>
            )}
          </div>
        )}
      </div>
    </li>
  );
}

/**
 * The «Qué hizo» link of an answer: opens the plain trace of its request. Somebody who may not see that request's trace
 * (another department's, say) gets a short «no access» line, never the steps. Self-contained: drop it under any answer.
 */
export function PlainTraceLink({ requestId, agentName, label, fullHref, testId = "plain-trace-link" }: { requestId: string; agentName?: (id: string) => string; label?: string; fullHref?: string; testId?: string }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" data-testid={testId} onClick={() => setOpen(true)} className="font-medium text-accent underline-offset-2 hover:underline">{label ?? t("plainTrace.open")}</button>
      {open && <PlainTraceModal requestId={requestId} agentName={agentName} fullHref={fullHref} onClose={() => setOpen(false)} />}
    </>
  );
}

function PlainTraceModal({ requestId, agentName, fullHref, onClose }: { requestId: string; agentName?: (id: string) => string; fullHref?: string; onClose: () => void }) {
  const { t } = useT();
  const [state, setState] = useState<{ kind: "loading" } | { kind: "ok"; trace: PlainTraceData } | { kind: "none" } | { kind: "error" }>({ kind: "loading" });
  useEffect(() => {
    let live = true;
    fetchPlainTrace(requestId).then((r) => live && setState(r ? { kind: "ok", trace: r.plain } : { kind: "none" }), () => live && setState({ kind: "error" }));
    return () => { live = false; };
  }, [requestId]);
  return (
    <Modal title={t("plainTrace.title")} onClose={onClose} testid="plain-trace-modal" wide>
      {state.kind === "loading" && <p className="text-sm text-mute">{t("plainTrace.loading")}</p>}
      {state.kind === "none" && <p role="alert" className="text-sm text-ink2">{t("plainTrace.unavailable")}</p>}
      {state.kind === "error" && <p role="alert" className="text-sm text-ink2">{t("plainTrace.loadFailed")}</p>}
      {state.kind === "ok" && <PlainTraceView trace={state.trace} agentName={agentName} />}
      {fullHref && <p className="mt-3 border-t border-line pt-2 text-xs"><a href={fullHref} data-testid="plain-trace-full" className="font-medium text-accent underline-offset-2 hover:underline">{t("plainTrace.fullTrace")}</a><ConceptHelp id="whatDid" className="ml-1.5" /></p>}
    </Modal>
  );
}
