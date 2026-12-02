"use client";
import { useMemo, useState } from "react";
import { call } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { canCancelRequest, cancelCounts, cancelSentence } from "@/lib/requestCancelLogic";
import { useStore } from "@/lib/store";
import { Btn } from "../../ui";

/**
 * "Cancelar pedido" of a request that is running or waiting. It asks first and says what will stop; on confirmation the
 * backend stops the running tasks, cancels the waiting ones and the open approvals (a held send never goes out), and the
 * request shows as Cancelado.
 */
export function CancelRequest({ requestId, status, className = "" }: { requestId: string; status: string; className?: string }) {
  const { t } = useT();
  const tasks = useStore((s) => s.tasks);
  const approvals = useStore((s) => s.approvals);
  const [step, setStep] = useState<"idle" | "confirm" | "busy" | "done" | "error">("idle");
  const counts = useMemo(() => cancelCounts(requestId, Object.values(tasks), Object.values(approvals)), [requestId, tasks, approvals]);
  const sentence = cancelSentence(counts, {
    tasks: (n) => t(n === 1 ? "work.run.cancel.tasks.one" : "work.run.cancel.tasks.other", { n }),
    approvals: (n) => t(n === 1 ? "work.run.cancel.approvals.one" : "work.run.cancel.approvals.other", { n }),
    and: t("work.run.cancel.and"),
    confirm: (parts) => t("work.run.cancel.confirm", { parts }),
    nothing: t("work.run.cancel.nothing"),
  });

  const cancel = async () => {
    setStep("busy");
    try {
      await call("POST", `/requests/${encodeURIComponent(requestId)}/cancel`, {});
      useStore.setState((s) => (s.requests[requestId] ? { requests: { ...s.requests, [requestId]: { ...s.requests[requestId], status: "cancelled" as const } } } : {}));
      setStep("done");
    } catch {
      setStep("error");
    }
  };

  if (step === "done" || status === "cancelled") {
    return <span data-testid={`cancelled-${requestId}`} className={`text-[12px] font-semibold text-mute ${className}`}>{t("work.run.cancel.done")}</span>;
  }
  if (!canCancelRequest(status)) return null;
  if (step === "idle") {
    return (
      <div className={className}>
        <Btn kind="ghost" data-testid={`cancel-request-${requestId}`} onClick={() => setStep("confirm")}>{t("work.run.cancel")}</Btn>
      </div>
    );
  }
  return (
    <div role="alertdialog" aria-label={t("work.run.cancel")} data-testid={`cancel-confirm-${requestId}`} className={`rounded-[10px] border border-line bg-panel2 p-2.5 ${className}`}>
      <p className="text-[12.5px] leading-snug text-ink">{sentence}</p>
      {step === "error" && <p role="alert" className="mt-1 text-[12px] text-err">{t("work.run.cancel.fail")}</p>}
      <div className="mt-2 flex flex-wrap gap-2">
        <Btn kind="danger" disabled={step === "busy"} data-testid={`cancel-yes-${requestId}`} onClick={() => void cancel()}>{step === "busy" ? t("work.run.cancel.busy") : t("work.run.cancel.yes")}</Btn>
        <Btn kind="ghost" disabled={step === "busy"} data-testid={`cancel-no-${requestId}`} onClick={() => setStep("idle")}>{t("work.run.cancel.no")}</Btn>
      </div>
    </div>
  );
}
