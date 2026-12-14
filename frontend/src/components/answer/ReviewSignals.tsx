"use client";
import { useT } from "@/lib/i18n";
import { placeOf, placeText, reasonKey, signalKey, signalsState, sortedSignals, type ReviewSignals as Signals } from "@/lib/answerSourcesLogic";

const TONE: Record<string, string> = {
  sourced: "border-brand/40 bg-brand/5 text-brand",
  calculated: "border-line bg-panel2 text-ink2",
  unsupported: "border-warn/50 bg-warn/10 text-ink",
};

/**
 * Every figure of a deliverable marked «con fuente», «calculado» (with its method) or «sin fuente — revísalo», and a clear
 * banner when any figure has nothing behind it. Self-contained: drop it above or below any deliverable.
 */
export function ReviewSignals({ signals, testId = "review-signals" }: { signals: Signals | null | undefined; testId?: string }) {
  const { t } = useT();
  const state = signalsState(signals);
  if (state === "none" || !signals) return null;
  const items = sortedSignals(signals.items);
  return (
    <div data-testid={testId} className="mt-1.5 space-y-1.5 text-[11.5px] text-ink2">
      {state === "banner" ? (
        <div role="alert" data-testid="review-banner" className="rounded-md border border-warn/50 bg-warn/10 p-2 font-medium text-ink">{t("reviewSignals.banner", { count: signals.unsupported })}</div>
      ) : (
        <div data-testid="review-ok" className="text-mute">{t("reviewSignals.allBacked")}</div>
      )}
      <div className="text-mute">{t("reviewSignals.summary", { sourced: signals.sourced, calculated: signals.calculated, unsupported: signals.unsupported })}</div>
      <ul className="space-y-1">
        {items.map((s, i) => {
          const pt = s.status === "sourced" ? placeText(placeOf(s.source)) : null;
          return (
            <li key={i} data-testid="review-signal" data-status={s.status} className="flex flex-wrap items-baseline gap-x-1.5">
              <span className="font-medium text-ink">{s.value}</span>
              {s.label ? <span className="text-mute">{s.label}</span> : null}
              <span className={`rounded-full border px-1.5 py-px text-[10.5px] font-semibold ${TONE[s.status] ?? TONE.unsupported}`}>{t(signalKey(s.status))}</span>
              {s.status === "calculated" && s.method ? <span className="text-mute">{t("reviewSignals.method", { method: s.method })}</span> : null}
              {pt ? <span className="text-mute">{t(pt.key, pt.params)}</span> : null}
              {s.status === "unsupported" && s.reason ? <span className="text-mute">{t(reasonKey(s.reason))}</span> : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
