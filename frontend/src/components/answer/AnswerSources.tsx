"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { locatePassage, type Located } from "@/lib/answerSourcesApi";
import { highlightParts, locatePath, placeOf, placeText, reasonKey, type PlaceSource } from "@/lib/answerSourcesLogic";
import { Modal } from "../templates/Modal";

export interface CitedClaim { value: string; label?: string; status?: string; reason?: string; source?: PlaceSource | null }

/**
 * «De dónde sale cada cifra»: every cited claim with its file, version and exact place (page, cell, slide). Clicking opens
 * the passage with the quote highlighted. Self-contained: drop it under any answer or deliverable.
 */
export function AnswerSources({ claims, testId = "answer-sources" }: { claims: CitedClaim[]; testId?: string }) {
  const { t } = useT();
  const [open, setOpen] = useState<CitedClaim | null>(null);
  const backed = claims.filter((c) => c.status === "verified" && c.source?.file_id);
  if (backed.length === 0) return null;
  return (
    <div data-testid={testId} className="mt-1.5 border-t border-line pt-1.5 text-[11.5px] text-ink2">
      <div className="font-semibold text-ink">{t("answerSources.title")} <ConceptHelp id="signals" className="ml-1.5" /></div>
      <ul className="mt-0.5 space-y-0.5">
        {backed.map((c, i) => {
          const s = c.source!;
          const pt = placeText(placeOf(s));
          const where = [s.title || (s.path ?? "").split("/").filter(Boolean).pop() || "", s.version ? t("answerSources.version", { version: s.version }) : "", pt ? t(pt.key, pt.params) : ""].filter(Boolean).join(" · ");
          const can = !!locatePath(s, c.value);
          return (
            <li key={i} className="flex flex-wrap items-baseline gap-x-1.5">
              <span className="font-medium text-ink">{c.value}</span>
              <span className="text-mute">{where}</span>
              {can && <button type="button" data-testid="answer-source-open" onClick={() => setOpen(c)} className="text-brand underline-offset-2 hover:underline">{t("answerSources.open")}</button>}
            </li>
          );
        })}
      </ul>
      {open && <SourceViewer claim={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

/** The file opened at the cited place, with the passage highlighted. A person who may not read the file is told so, nothing more. */
export function SourceViewer({ claim, onClose }: { claim: CitedClaim; onClose: () => void }) {
  const { t } = useT();
  const [state, setState] = useState<{ kind: "loading" } | { kind: "ok"; at: Located } | { kind: "error"; noAccess: boolean }>({ kind: "loading" });
  const path = locatePath(claim.source, claim.value);
  useEffect(() => {
    let live = true;
    if (!path) { setState({ kind: "error", noAccess: false }); return; }
    locatePassage(path).then((at) => live && setState({ kind: "ok", at }), (e) => live && setState({ kind: "error", noAccess: e instanceof ApiError && e.status === 404 }));
    return () => { live = false; };
  }, [path]);
  const pt = placeText(placeOf(claim.source));
  const title = [claim.source?.title || (claim.source?.path ?? "").split("/").filter(Boolean).pop() || "", pt ? t(pt.key, pt.params) : ""].filter(Boolean).join(" · ");
  return (
    <Modal title={title || t("answerSources.title")} onClose={onClose} testid="source-viewer" wide>
      {state.kind === "loading" && <p className="text-sm text-mute">{t("answerSources.loading")}</p>}
      {state.kind === "error" && <p role="alert" className="text-sm text-ink2">{state.noAccess ? t("answerSources.noAccess") : t("answerSources.failed")}</p>}
      {state.kind === "ok" && !state.at.found && <p role="alert" data-testid="source-not-found" className="rounded-md border border-warn/40 bg-warn/5 p-2 text-sm text-ink2">{t("answerSources.notFound")}</p>}
      {state.kind === "ok" && state.at.found && <Passage at={state.at} value={claim.value} />}
    </Modal>
  );
}

const clamp01 = (n: number) => Math.min(1, Math.max(0, Number.isFinite(n) ? n : 0));

function Passage({ at, value }: { at: Located; value: string }) {
  const { t } = useT();
  const miss = at.contains === false && !!value;
  return (
    <div className="space-y-2 text-sm">
      <div className="text-xs font-medium text-ink2">{t("answerSources.found")}</div>
      {miss && <p role="alert" className="rounded-md border border-warn/40 bg-warn/5 p-2 text-xs text-ink2">{t("answerSources.notFound")}</p>}
      {at.rows && at.rows.length > 0 ? (
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="w-full border-collapse text-xs">
            <tbody>
              {at.rows.map((r) => (
                <tr key={r.row} className={r.header ? "bg-panel2 font-semibold" : ""}>
                  {r.cells.map((c) => (
                    <td key={c.ref} className={`border-b border-line px-2 py-1 ${c.hit ? "bg-brand/15 font-semibold text-ink" : c.in ? "bg-brand/5" : ""}`}>{c.text}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p data-testid="source-passage" className="whitespace-pre-wrap rounded-md border border-line bg-panel2 p-3 leading-relaxed text-ink">
          {highlightParts(at.text ?? "", at.highlights).map((p, i) => p.hit ? <mark key={i} className="rounded bg-brand/20 px-0.5 text-ink">{p.text}</mark> : <span key={i}>{p.text}</span>)}
        </p>
      )}
      {at.regions && at.regions.length > 0 && (
        <div data-testid="source-regions" aria-label={t("answerSources.regions")} className="relative mx-auto aspect-[3/4] w-40 rounded-sm border border-line bg-white">
          {at.regions.map((r, i) => (
            <span key={i} data-testid="source-region" className="absolute rounded-[2px] border border-brand bg-brand/20"
              style={{ left: `${clamp01(r.x) * 100}%`, top: `${clamp01(r.y) * 100}%`, width: `${clamp01(r.w) * 100}%`, height: `${clamp01(r.h) * 100}%` }} />
          ))}
        </div>
      )}
      {at.from_ocr && <p className="text-xs text-mute">{t("answerSources.scanNote")}</p>}
    </div>
  );
}

export { reasonKey };
