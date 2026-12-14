"use client";
import { useT } from "@/lib/i18n";
import { answerPending, keepFills, undoFills, useAssist } from "@/lib/uiActions/assistant";

/** What the interface assistant shows over any screen: the trail while it works («Haciendo: Mi departamento › Presupuesto»),
 *  the question before anything is saved or sent, and the preview bar of filled fields with «Dejar así» / «Deshacer». */
export function AssistHost() {
  const { t } = useT();
  const trail = useAssist((s) => s.trail);
  const pending = useAssist((s) => s.pending);
  const preview = useAssist((s) => s.preview);
  const filled = Object.values(preview).reduce((n, f) => n + f.length, 0);
  if (!trail && !pending && filled === 0) return null;
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(env(safe-area-inset-bottom)+84px)] z-[95] flex flex-col items-center gap-2 px-3 md:bottom-6" data-testid="assist-host">
      {trail && !pending && (
        <div role="status" aria-live="polite" data-testid="assist-trail" className="pointer-events-auto max-w-full truncate rounded-[10px] border border-line bg-panel px-3 py-2 text-[13px] text-ink shadow-float">
          {t("vm.doing", { trail })}
        </div>
      )}
      {pending && (
        <div role="alertdialog" aria-live="assertive" aria-label={pending.label} data-testid="assist-confirm" className="pointer-events-auto w-full max-w-[420px] rounded-[10px] border border-accent bg-panel p-3 shadow-float">
          {pending.text && <p className="mb-1 text-[13px] text-ink">{pending.text}</p>}
          <p className="mb-2 text-[13px] font-semibold text-ink">{pending.label}</p>
          <div className="flex gap-2">
            <button type="button" data-testid="assist-yes" onClick={() => answerPending(true)} className="h-10 flex-1 rounded-[10px] bg-accent px-3 text-[13px] font-semibold text-white transition hover:bg-accent-hover">{t("vm.yes")}</button>
            <button type="button" data-testid="assist-no" onClick={() => answerPending(false)} className="h-10 flex-1 rounded-[10px] border border-line bg-panel px-3 text-[13px] font-semibold text-ink2 transition hover:bg-panel2">{t("vm.no")}</button>
          </div>
        </div>
      )}
      {!pending && filled > 0 && (
        <div role="status" data-testid="assist-preview" className="pointer-events-auto flex max-w-full items-center gap-2 rounded-[10px] border border-line bg-panel px-3 py-2 text-[13px] text-ink shadow-float">
          <span className="min-w-0 truncate">{t("vm.previewed", { n: filled })}</span>
          <button type="button" data-testid="assist-keep" onClick={keepFills} className="h-8 shrink-0 rounded-[8px] px-2 font-semibold text-accent transition hover:bg-accent-soft">{t("vm.keep")}</button>
          <button type="button" data-testid="assist-undo" onClick={() => { undoFills(); }} className="h-8 shrink-0 rounded-[8px] border border-line px-2 font-semibold text-ink2 transition hover:bg-panel2">{t("vm.undo")}</button>
        </div>
      )}
    </div>
  );
}
