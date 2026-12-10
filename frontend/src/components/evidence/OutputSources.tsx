"use client";
import { fmtDateTime, useT } from "@/lib/i18n";
import type { StructuredOutput } from "@/lib/types";
import { groupSources, shortHash, signedReviewers, sourceLabel, sourcesState, type OutputSource } from "@/lib/sourcesLogic";

/** «Fuentes» of a deliverable: what the task really read, the warning of a financial deliverable without any, and who signed it. */
export function OutputSources({ output }: { output: StructuredOutput }) {
  const { t } = useT();
  const state = sourcesState(output);
  const reviewers = signedReviewers(output);
  if (state === "none" && reviewers.length === 0) return null;
  return (
    <div data-testid="output-sources" className="mt-1.5 space-y-1.5 border-t border-line pt-1.5 text-[11.5px] text-ink2">
      {state === "missing" && (
        <div data-testid="output-no-sources" role="alert" className="rounded-md border border-warn/40 bg-warn/5 p-2 text-ink2">
          <span className="font-semibold text-ink">{t("sources.none")}.</span> {t("sources.missing")}
        </div>
      )}
      {state === "listed" && (
        <div>
          <div className="font-semibold text-ink">{t("sources.title")}</div>
          {groupSources(output.sources).map((g) => (
            <div key={g.kind} className="mt-0.5">
              <div className="text-mute">{t(`sources.kind.${g.kind}`)}</div>
              <ul className="ml-3 list-disc">
                {g.items.map((s, i) => <li key={`${g.kind}-${i}`}><SourceLine s={s} /></li>)}
              </ul>
            </div>
          ))}
        </div>
      )}
      {reviewers.map((r, i) => (
        <div key={i} data-testid="output-reviewed" className="text-mute">
          {t("sources.reviewed", { count: (r.by ?? []).length })} · {fmtDateTime(r.at)}
          {r.note ? <> · {t("sources.reviewedNote", { note: r.note })}</> : null}
        </div>
      ))}
    </div>
  );
}

function SourceLine({ s }: { s: OutputSource }) {
  const { t } = useT();
  const hash = shortHash(s.sha256);
  return (
    <span>
      <span className="text-ink">{sourceLabel(s)}</span>
      {s.kind === "file" && s.version ? <span className="text-mute"> · {t("sources.version", { version: s.version })}</span> : null}
      {s.kind === "file" && hash ? <span className="text-mute"> · {t("sources.hash", { hash })}</span> : null}
      {s.kind === "conn" && s.items ? <span className="text-mute"> · {t("sources.items", { count: s.items })}</span> : null}
      {s.kind === "conn" && s.query ? <span className="text-mute"> · {t("sources.query", { query: s.query })}</span> : null}
    </span>
  );
}
