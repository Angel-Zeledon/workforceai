"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { Btn } from "../ui";
import { exceptionalApi } from "@/lib/exceptionalApi";

/** In «Te necesitan»: the second person approves or rejects a request of exceptional access (never the one who asked). */
export function ExceptionalDecision({ id, onAnswered, onError }: { id: string; onAnswered: () => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const run = async (approve: boolean) => { setBusy(true); try { await exceptionalApi.decide(id, approve); onAnswered(); } catch (e) { onError(e); } setBusy(false); };
  return (
    <div data-testid={`exceptional-decision-${id}`} className="flex flex-wrap items-center gap-2">
      <Btn kind="primary" disabled={busy} data-testid={`exceptional-approve-${id}`} onClick={() => void run(true)}>{t("func.xa.approve")}</Btn>
      <Btn kind="ghost" disabled={busy} data-testid={`exceptional-reject-${id}`} onClick={() => void run(false)}>{t("func.xa.reject")}</Btn>
      <span className="basis-full text-[11px] text-mute">{t("func.xa.decideNote")}</span>
    </div>
  );
}
