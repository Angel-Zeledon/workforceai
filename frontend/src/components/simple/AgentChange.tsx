"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { errorText } from "@/lib/errors";
import { agentChangeApi } from "@/lib/agentChangeApi";
import { CHANGE_MAX, NOTE_MAX, answerIssue, changeIssue, forAgent, statusKey, type ChangeRequest } from "@/lib/agentChangeLogic";
import { Icon } from "../icons";
import { Modal } from "../templates/Modal";

const field = "w-full resize-none rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent";
const btnPrimary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const btnGhost = "rounded-md border border-line-strong px-3 py-1.5 text-[13px] font-medium text-ink2 hover:bg-panel2 disabled:opacity-60";

/** «Pedir un cambio a mi agente» (employee chat): a button next to the chat box that opens the form, with the answers the
 *  person got. The request lands in "Te necesitan" of whoever answers for the agent; this only presents what the server
 *  returns. A dot says there are answers not read yet. */
export function AgentChangeButton({ agentId, agentName, menu = false, onOpen }: { agentId: string; agentName: string; menu?: boolean; onOpen?: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [unseen, setUnseen] = useState(0);
  const refresh = useCallback(() => { agentChangeApi.mine().then((m) => setUnseen(m.unseen)).catch(() => setUnseen(0)); }, []);
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 60_000);
    window.addEventListener("focus", refresh);
    return () => { clearInterval(timer); window.removeEventListener("focus", refresh); };
  }, [refresh]);
  return (
    <>
      <button type="button" onClick={() => { setOpen(true); onOpen?.(); }} data-testid="agent-change-open"
        className={menu ? "relative flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left text-[13px] text-ink2 hover:bg-panel2" : "relative inline-flex items-center gap-1.5 rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[12.5px] font-medium text-ink2 transition-colors hover:border-accent hover:text-ink"}>
        <Icon name="bot" size={14} />{t("empchg.open")}
        {unseen > 0 && <span data-testid="agent-change-new" role="status" aria-label={t("empchg.new")} className="absolute -right-1 -top-1 h-2.5 w-2.5 rounded-full border-2 border-bg bg-accent" />}
      </button>
      {open && <ChangeDialog agentId={agentId} agentName={agentName} onClose={() => { setOpen(false); refresh(); }} />}
    </>
  );
}

function ChangeDialog({ agentId, agentName, onClose }: { agentId: string; agentName: string; onClose: () => void }) {
  const { t } = useT();
  const [text, setText] = useState("");
  const [rows, setRows] = useState<ChangeRequest[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const first = agentName.split(" ")[0] || agentName;

  const load = useCallback(() => {
    agentChangeApi.mine().then((m) => {
      setRows(m.requests);
      if (m.unseen > 0) void agentChangeApi.seen().catch(() => { /* the dot stays until the next time */ });
    }).catch((e) => { setRows([]); setError(errorText(e, { fallbackKey: "empchg.err.load" })); });
  }, []);
  useEffect(load, [load]);

  const issue = changeIssue(text);
  const send = async () => {
    if (issue) { setError(t(issue === "empty" ? "empchg.err.empty" : "empchg.err.long")); return; }
    setBusy(true); setError(null); setSent(false);
    try {
      await agentChangeApi.ask(agentId, text.trim());
      setText(""); setSent(true); load();
    } catch (e) {
      setError(e instanceof ApiError && e.status === 400 ? t("empchg.err.invalid") : errorText(e, { fallbackKey: "empchg.err.invalid" }));
    } finally { setBusy(false); }
  };

  return (
    <Modal title={t("empchg.title")} onClose={onClose} testid="agent-change">
      <div className="grid gap-4">
        <p className="text-[12.5px] leading-relaxed text-mute">{t("empchg.intro", { name: first })}</p>
        <label className="block text-[12px] font-medium text-ink2">{t("empchg.label")}
          <textarea value={text} onChange={(e) => { setText(e.target.value); setSent(false); }} rows={3} maxLength={CHANGE_MAX + 200} data-testid="agent-change-text"
            placeholder={t("empchg.placeholder")} className={`${field} mt-1`} />
        </label>
        {error && <p role="alert" className="text-[12px] text-err">{error}</p>}
        {sent && <p role="status" data-testid="agent-change-sent" className="text-[12.5px] text-ok">{t("empchg.sent", { name: first })}</p>}
        <div className="flex justify-end">
          <button type="button" disabled={busy || !text.trim()} onClick={() => void send()} data-testid="agent-change-send" className={btnPrimary}>
            {t(busy ? "empchg.sending" : "empchg.send")}
          </button>
        </div>

        <section aria-label={t("empchg.mine")}>
          <h3 className="mb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-mute">{t("empchg.mine")}</h3>
          {rows && rows.length === 0 && <p className="text-[12.5px] text-mute">{t("empchg.none")}</p>}
          <ul data-testid="agent-change-list" className="space-y-2">
            {rows && forAgent(rows, agentId).map((r) => (
              <li key={r.id} data-testid="agent-change-row" data-status={r.status} className="rounded-[10px] border border-line px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] text-mute">
                  <span className={`rounded-full px-2 py-0.5 font-semibold ${r.status === "done" ? "bg-ok/10 text-ok" : r.status === "declined" ? "bg-err/10 text-err" : "bg-accent/10 text-accent"}`}>{t(statusKey(r.status))}</span>
                  {r.agent_name && <span>{t("empchg.about", { agent: r.agent_name })}</span>}
                  <span className="ml-auto">{fmtDateTime(r.created_at)}</span>
                </div>
                <p className="mt-1 break-words text-[13px] leading-snug text-ink [overflow-wrap:anywhere]">{r.text}</p>
                {r.status !== "pending" && r.note && (
                  <p className="mt-1.5 break-words rounded-md bg-panel2 px-2.5 py-1.5 text-[12.5px] leading-snug text-ink2 [overflow-wrap:anywhere]">
                    <span className="font-medium text-ink">{r.answered_by ? t("empchg.answer", { name: r.answered_by }) : t("empchg.answer.anon")}: </span>{r.note}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </Modal>
  );
}

/** In "Te necesitan": whoever answers for the agent says it is done or will not be done, with a short note the employee
 *  reads. The change itself is made in the agent's own configuration screen, which this only links to (the server keeps
 *  its permissions and audit). */
export function AgentChangeDecision({ id, agentId, onOpenAgent, onAnswered, onError }: {
  id: string; agentId: string; onOpenAgent: (agentId: string) => void; onAnswered: () => void; onError: (e: unknown) => void;
}) {
  const { t } = useT();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const answer = async (done: boolean) => {
    const issue = answerIssue(done, note);
    if (issue) { setHint(t(issue === "reason" ? "empchg.err.reason" : "empchg.err.noteLong")); return; }
    setHint(null); setBusy(true);
    try { await (done ? agentChangeApi.done(id, note.trim()) : agentChangeApi.decline(id, note.trim())); onAnswered(); }
    catch (e) { onError(e); }
    setBusy(false);
  };
  return (
    <div data-testid={`agent-change-decision-${id}`} className="w-full space-y-2">
      <label className="block text-[12px] text-ink2">{t("empchg.noteLabel")}
        <textarea value={note} onChange={(e) => { setNote(e.target.value); setHint(null); }} rows={2} maxLength={NOTE_MAX + 100} placeholder={t("empchg.notePh")}
          data-testid={`agent-change-note-${id}`} className={`${field} mt-1`} />
      </label>
      {hint && <p role="alert" className="text-[12px] text-err">{hint}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={busy} onClick={() => onOpenAgent(agentId)} data-testid={`agent-change-configure-${id}`} className={btnGhost}>{t("empchg.configure")}</button>
        <button type="button" disabled={busy} onClick={() => void answer(true)} data-testid={`agent-change-done-${id}`} className={btnPrimary}>{t("empchg.done")}</button>
        <button type="button" disabled={busy} onClick={() => void answer(false)} data-testid={`agent-change-decline-${id}`} className={btnGhost}>{t("empchg.decline")}</button>
      </div>
    </div>
  );
}
