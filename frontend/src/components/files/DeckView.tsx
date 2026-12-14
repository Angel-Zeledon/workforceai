"use client";
import { useT } from "@/lib/i18n";
import type { PreviewSlide } from "@/lib/drive";

/** The slides of a presentation, read by the server (the browser never parses the file): one card per slide with its title,
 *  its text and the speaker notes. */
export function DeckView({ slides }: { slides: PreviewSlide[] }) {
  const { t } = useT();
  if (slides.length === 0) return <div className="p-6 text-center text-xs text-mute">{t("fileviewer.empty")}</div>;
  return (
    <ol data-testid="deck-view" className="space-y-3">
      {slides.map((s, i) => (
        <li key={i} className="rounded-[10px] border border-line bg-white p-3">
          <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-mute">{t("fileviewer.slide", { n: i + 1 })}</div>
          <div className="text-sm font-semibold text-ink">{s.title || t("fileviewer.slideUntitled")}</div>
          {s.lines.length > 0 && (
            <ul className="mt-1.5 space-y-0.5 text-xs leading-relaxed text-ink2">
              {s.lines.map((l, j) => <li key={j}>{l}</li>)}
            </ul>
          )}
          {s.notes && (
            <div className="mt-2 rounded-md bg-surface px-2 py-1.5 text-[11px] leading-relaxed text-mute">
              <span className="font-semibold">{t("fileviewer.speakerNotes")}: </span>{s.notes}
            </div>
          )}
        </li>
      ))}
    </ol>
  );
}
