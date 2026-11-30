"use client";
import { useT } from "@/lib/i18n";
import { draftDiff, type DraftText } from "@/lib/approvalEvidenceLogic";

/** What changed between the agent's draft and what will be sent: additions green, removals struck through, and the
 *  same information as text for screen readers ("added: ...", "removed: ..."). Nothing when nothing changed. */
export function DraftDiff({ original, current, showNote = false }: { original: DraftText; current: DraftText; showNote?: boolean }) {
  const { t } = useT();
  const fields = draftDiff(original, current);
  if (fields.length === 0) return null;
  return (
    <section data-testid="ctl-draft-diff" aria-label={t("draft.diff.title")} className="mt-2 rounded-xl border border-line bg-panel p-2">
      <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-mute">{t("draft.diff.title")}</h4>
      {fields.map(({ field, parts }) => (
        <div key={field} data-testid={`ctl-draft-diff-${field}`} className="mb-1 last:mb-0">
          <div className="text-[11px] font-semibold text-ink2">{t(`ctl.draft.${field}`)}</div>
          <p className="whitespace-pre-wrap break-words text-xs leading-snug text-ink">
            {parts.map((p, i) => p.op === "eq" ? <span key={i}>{p.text}</span>
              : p.op === "add" ? <ins key={i} className="rounded-sm bg-green-100 text-green-900 no-underline"><span className="sr-only">{t("draft.diff.added")}: </span>{p.text}</ins>
              : <del key={i} className="rounded-sm bg-red-50 text-red-800 line-through"><span className="sr-only">{t("draft.diff.removed")}: </span>{p.text}</del>)}
          </p>
        </div>
      ))}
      {showNote && <p className="mt-1 text-[10px] text-mute">{t("draft.diff.note")}</p>}
    </section>
  );
}
