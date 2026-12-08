"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { deskApi } from "@/lib/deskApi";
import { MAX_QUESTION, canAsk, newestFirst, reasonKey, statusKey, type DeskAsked, type DeskDoor } from "@/lib/deskLogic";
import { Modal } from "../templates/Modal";

const SEEN_KEY = "desk.seen";
const btnPrimary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const field = "w-full rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent";

function readSeen(): Set<string> {
  try { return new Set<string>(JSON.parse(localStorage.getItem(SEEN_KEY) ?? "[]")); } catch { return new Set(); }
}

/** «Preguntar a un departamento»: any employee asks a department's help desk. The person sees only the answer, the names
 *  of the documents it rests on and the state of their own questions; the server decides what is ever sent here. */
export function DeskAsk({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const [doors, setDoors] = useState<DeskDoor[] | null>(null);
  const [mine, setMine] = useState<DeskAsked[]>([]);
  const [office, setOffice] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadMine = useCallback(() => { deskApi.mine().then((m) => setMine(newestFirst(m))).catch(() => {}); }, []);
  useEffect(() => {
    deskApi.departments().then((d) => { setDoors(d); if (d.length === 1) setOffice(d[0].office_id); }).catch((e) => { setDoors([]); setError(errorText(e, { fallbackKey: "desk.loadError" })); });
    loadMine();
    const timer = setInterval(loadMine, 20000); // the answer of a person arrives while this stays open
    return () => clearInterval(timer);
  }, [loadMine]);
  useEffect(() => { // what I have seen is not announced again
    if (mine.length === 0) return;
    const seen = readSeen();
    for (const q of mine) if (q.status === "answered_person") seen.add(q.id);
    try { localStorage.setItem(SEEN_KEY, JSON.stringify([...seen].slice(-200))); } catch { /* private mode */ }
  }, [mine]);

  const send = async () => {
    if (!canAsk(office, text) || busy) return;
    setBusy(true); setError(null);
    try { await deskApi.ask(office, text.trim()); setText(""); loadMine(); }
    catch (e) { setError(errorText(e, { fallbackKey: "desk.error" })); }
    finally { setBusy(false); }
  };

  return (
    <Modal title={t("desk.title")} onClose={onClose} testid="desk-ask" wide>
      <p className="text-[13px] leading-relaxed text-ink2">{t("desk.lead")}</p>
      {doors && doors.length === 0 ? (
        <p data-testid="desk-none" className="mt-3 text-[13px] text-mute">{t("desk.none")}</p>
      ) : (
        <div className="mt-3 space-y-2">
          <label className="block text-[12px] font-semibold text-ink2">{t("desk.dept")}
            <select data-testid="desk-dept" value={office} onChange={(e) => setOffice(e.target.value)} className={`${field} mt-1`}>
              <option value="">{t("desk.pick")}</option>
              {(doors ?? []).map((d) => <option key={d.office_id} value={d.office_id}>{d.name}</option>)}
            </select>
          </label>
          <label className="block text-[12px] font-semibold text-ink2">{t("desk.question")}
            <textarea data-testid="desk-text" value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={MAX_QUESTION} placeholder={t("desk.placeholder")} className={`${field} mt-1 resize-none`} />
          </label>
          {error && <p role="alert" data-testid="desk-error" className="text-[12.5px] font-semibold text-red-600">{error}</p>}
          <button type="button" data-testid="desk-send" disabled={busy || !canAsk(office, text)} onClick={() => void send()} className={btnPrimary}>{busy ? t("desk.sending") : t("desk.send")}</button>
        </div>
      )}
      <h3 className="mt-5 text-[13px] font-semibold text-ink">{t("desk.mine")}</h3>
      {mine.length === 0 ? <p className="mt-1 text-[12.5px] text-mute">{t("desk.mine.empty")}</p> : (
        <ul data-testid="desk-mine" className="mt-2 max-h-[40vh] space-y-2 overflow-y-auto">
          {mine.map((q) => (
            <li key={q.id} data-testid="desk-mine-row" data-status={q.status} className="rounded-[10px] border border-line px-3 py-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-mute">
                <span className="font-semibold text-ink2">{q.office_name}</span>
                <span>{fmtDateTime(q.created_at)}</span>
              </div>
              <p className="mt-1 text-[13px] text-ink">{q.text}</p>
              <p className="mt-1 text-[11.5px] font-semibold text-accent">{t(statusKey(q.status))}</p>
              {q.status === "escalated" && <p className="text-[12px] text-mute">{t(reasonKey(q.reason))} {t("desk.waiting", { dept: q.office_name })}</p>}
              {q.answer && <p data-testid="desk-answer" className="mt-1 whitespace-pre-wrap text-[13px] leading-relaxed text-ink2">{q.answer}</p>}
              {q.status === "answered_person" && q.answered_by && <p className="text-[11.5px] text-mute">{t("desk.answeredBy", { name: q.answered_by })}</p>}
              {q.cites.length > 0 && <p data-testid="desk-cites" className="mt-0.5 text-[11.5px] text-mute">{t("desk.sources", { names: q.cites.join(", ") })}</p>}
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}
