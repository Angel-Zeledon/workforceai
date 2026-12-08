"use client";
import { useState } from "react";
import { intlLocale, useT } from "@/lib/i18n";
import { tenureApi } from "@/lib/tenureApi";
import type { DirectoryEntry } from "@/lib/officesLogic";
import { EXTEND_CHOICES, copiedLine, inHand, leftNote, stayLine, tenureErrKey, untilValid } from "@/lib/tenureLogic";
import type { CopiedFrom, TemporaryInfo } from "@/lib/tenureLogic";
import { btnGhost, inputCls } from "../org/shared";

/** The line of a card: "Ayudante temporal · termina el 31 de diciembre", and "Termina en 3 días" while it is about to end. */
export function TemporaryLine({ id, temporary }: { id: string; temporary?: TemporaryInfo }) {
  const { t } = useT();
  if (!temporary) return null;
  const line = stayLine(temporary, intlLocale());
  const note = leftNote(temporary);
  return (
    <span data-testid={`temp-line-${id}`} data-status={temporary.status} className={temporary.status === "ended" ? "text-ink2" : temporary.status === "ending" ? "font-semibold text-amber-700" : "text-ink2"}>
      {t(line.key, line.vars)}{note ? ` · ${t(note.key, note.vars)}` : ""}
    </span>
  );
}

/** "Copiado del catálogo: Valeria de Legal". */
export function CopiedLine({ id, from }: { id: string; from?: CopiedFrom }) {
  const { t } = useT();
  if (!from) return null;
  const line = copiedLine(from);
  return <span data-testid={`copied-line-${id}`}>{t(line.key, line.vars)}</span>;
}

const today = () => new Date().toISOString().slice(0, 10);

/**
 * Section of the agent's sheet: the end date of a temporary helper (what it does when it ends, what it finishes), the way
 * to extend it or let it end for whoever the server says may, and where a catalog copy came from. Nothing is shown for an
 * ordinary agent. The server decides who may change it; the buttons only appear for them.
 */
export function TenureSection({ entry, onChanged }: { entry: Pick<DirectoryEntry, "id" | "temporary" | "copied_from">; onChanged: () => void }) {
  const { t } = useT();
  const [until, setUntil] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmEnd, setConfirmEnd] = useState(false);
  const temp = entry.temporary;
  if (!temp && !entry.copied_from) return null;

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError("");
    try { await fn(); setUntil(""); setConfirmEnd(false); onChanged(); }
    catch (e) { setError(t(tenureErrKey(e), { max: temp?.max_days ?? 180 })); }
    finally { setBusy(false); }
  };
  const hand = temp ? inHand(temp) : null;
  const ended = temp?.status === "ended";

  return (
    <section aria-labelledby="where-tenure" className="border-b border-line pb-4" data-testid="where-tenure">
      <h2 id="where-tenure" className="text-[14px] font-semibold">{t(temp ? "helper2.section.temporary" : "helper2.section.copy")}</h2>
      {temp && (
        <>
          <p className="mt-1 text-[13px]"><TemporaryLine id={entry.id} temporary={temp} /></p>
          <p className="text-[12px] text-mute">{t(ended ? "helper2.hint.ended" : "helper2.hint.active")}</p>
          {hand && <p data-testid="temp-in-hand" className="mt-1 text-[12px] text-ink2">{t(hand.key, hand.vars)}</p>}
          {temp.can_manage && (
            <div className="mt-2 grid gap-2" data-testid="temp-manage">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[12px] font-semibold">{t(ended ? "helper2.extend.bring" : "helper2.extend.label")}</span>
                {EXTEND_CHOICES.map((n) => (
                  <button key={n} type="button" disabled={busy} data-testid={`temp-extend-${n}`} onClick={() => void run(() => tenureApi.set(entry.id, { days: n }))} className={btnGhost}>{t("helper2.extend.days", { n })}</button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="text-[12px] font-semibold" htmlFor="temp-until">{t("helper2.extend.until")}</label>
                <input id="temp-until" type="date" min={today()} value={until} onChange={(e) => setUntil(e.target.value)} data-testid="temp-until" className={`${inputCls} w-auto`} />
                <button type="button" disabled={busy || !untilValid(until, today(), temp.max_days)} data-testid="temp-until-go" onClick={() => void run(() => tenureApi.set(entry.id, { until }))} className={btnGhost}>{t("helper2.extend.go")}</button>
              </div>
              {!ended && (confirmEnd
                ? (
                  <div className="grid gap-2 rounded-md border border-line bg-panel2 p-2" data-testid="temp-end-confirm">
                    <p className="text-[12px] text-ink2">{t("helper2.end.confirm")}</p>
                    <div className="flex flex-wrap gap-2">
                      <button type="button" disabled={busy} data-testid="temp-end-yes" onClick={() => void run(() => tenureApi.end(entry.id))} className={btnGhost}>{t("helper2.end.yes")}</button>
                      <button type="button" disabled={busy} onClick={() => setConfirmEnd(false)} className={btnGhost}>{t("helper2.end.no")}</button>
                    </div>
                  </div>
                )
                : <div><button type="button" disabled={busy} data-testid="temp-end" onClick={() => setConfirmEnd(true)} className={btnGhost}>{t("helper2.end.now")}</button></div>)}
              {error && <p role="alert" data-testid="temp-error" className="text-[12px] font-semibold text-red-600">{error}</p>}
            </div>
          )}
        </>
      )}
      {entry.copied_from && (
        <div className={temp ? "mt-3" : "mt-1"}>
          <p className="text-[13px]"><CopiedLine id={entry.id} from={entry.copied_from} /></p>
          <p className="text-[12px] text-mute">{t("helper2.copied.hint")}</p>
        </div>
      )}
    </section>
  );
}
