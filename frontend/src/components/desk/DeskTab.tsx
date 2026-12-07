"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { deskApi } from "@/lib/deskApi";
import { drive, parentOf, type Listing } from "@/lib/drive";
import { officesApi } from "@/lib/officesApi";
import { DESK_FILTERS, answeringAgents, baseName, canAnswer, filterQuestions, newestFirst, reasonKey, statusKey, togglePath, type DeskFilter, type DeskQuestion, type DeskSettings } from "@/lib/deskLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

/** The «Ventanilla» tab of a department: the leader opens the desk, picks the agent and what is published; the people of
 *  the department see who asked what, answer what was passed to them and mark a wrong answer. */
export function DeskTab({ officeId, officeName }: { officeId: string; officeName: string }) {
  const { t } = useT();
  const [st, setSt] = useState<DeskSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    deskApi.settings(officeId, officeName).then(setSt).catch((e) => setError(errorText(e, { fallbackKey: "desk.loadError" })));
  }, [officeId, officeName]);
  useEffect(load, [load]);
  if (error) return <p role="alert" className="text-sm font-semibold text-red-600">{error}</p>;
  if (!st) return <div className="text-sm text-mute">{t("org.loading")}</div>;
  return (
    <div className="grid gap-6" data-testid="desk-tab">
      {st.can_manage && <Settings st={st} officeName={officeName} onSaved={setSt} />}
      {st.enabled && st.can_answer && <Questions officeId={officeId} />}
      {!st.can_manage && !st.enabled && <p className="text-[13px] text-mute">{t("desk.settings.off")}</p>}
    </div>
  );
}

function Settings({ st, officeName, onSaved }: { st: DeskSettings; officeName: string; onSaved: (s: DeskSettings) => void }) {
  const { t } = useT();
  const [enabled, setEnabled] = useState(st.enabled);
  const [agent, setAgent] = useState(st.agent_id);
  const [paths, setPaths] = useState<string[]>(st.paths ?? []);
  const [agents, setAgents] = useState<{ id: string; name: string; office_id?: string }[]>([]);
  const [listing, setListing] = useState<Listing | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => { officesApi.directory().then((d) => setAgents(d.agents.map((a) => ({ id: a.id, name: a.name, office_id: a.office_id })))).catch(() => {}); }, []);
  useEffect(() => { // what the department could publish: the files and folders of its own office folder
    if (!st.folder) { setListing(null); return; }
    drive.list(parentOf(st.folder)).then(setListing).catch(() => setListing(null));
  }, [st.folder]);

  const options = answeringAgents(agents, st.office_id);
  const save = async () => {
    setBusy(true); setMsg(null);
    try { const s = await deskApi.save(st.office_id, { enabled, agent_id: agent, paths }, officeName); onSaved(s); setMsg({ ok: true, text: t("desk.settings.saved") }); }
    catch (e) { setMsg({ ok: false, text: errorText(e, { fallbackKey: "desk.settings.error" }) }); }
    finally { setBusy(false); }
  };
  const candidates = listing ? [...listing.folders.filter((f) => f.path !== st.folder).map((f) => ({ path: f.path, name: f.name })), ...listing.files.map((f) => ({ path: f.path, name: f.name }))] : [];

  return (
    <section data-testid="desk-settings" className="grid max-w-2xl gap-3">
      <div>
        <h2 className="text-[15px] font-semibold text-ink">{t("desk.settings.title")}</h2>
        <p className="mt-1 text-[13px] text-mute">{t("desk.settings.hint")}</p>
      </div>
      <label className="flex items-center gap-2 text-[13px] font-semibold text-ink">
        <input data-testid="desk-enabled" type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />{t("desk.settings.on")}
      </label>
      <label className="grid gap-1 text-[12px] font-semibold text-ink2">{t("desk.settings.agent")}
        <select data-testid="desk-agent" value={agent} onChange={(e) => setAgent(e.target.value)} className={inputCls}>
          <option value="">{t("desk.settings.noAgent")}</option>
          {options.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
      </label>
      {st.folder && (
        <div className="grid gap-1.5 rounded-[10px] border border-line px-3 py-2.5">
          <p className="text-[12.5px] text-ink2">{t("desk.settings.folder", { name: baseName(st.folder) })}</p>
          {candidates.length > 0 && <p className="text-[12px] font-semibold text-ink2">{t("desk.settings.paths")}</p>}
          <ul className="grid gap-1" data-testid="desk-paths">
            {candidates.map((c) => (
              <li key={c.path}><label className="flex items-center gap-2 text-[12.5px] text-ink2">
                <input type="checkbox" checked={paths.includes(c.path)} onChange={(e) => setPaths(togglePath(paths, c.path, e.target.checked))} />{c.name}
              </label></li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex items-center gap-3">
        <button type="button" data-testid="desk-save" disabled={busy || (enabled && !agent)} onClick={() => void save()} className={btnPrimary}>{t("desk.settings.save")}</button>
        {msg && <span role={msg.ok ? "status" : "alert"} className={`text-[12.5px] font-semibold ${msg.ok ? "text-ink2" : "text-red-600"}`}>{msg.text}</span>}
      </div>
    </section>
  );
}

function Questions({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [list, setList] = useState<DeskQuestion[] | null>(null);
  const [filter, setFilter] = useState<DeskFilter>("escalated");
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => { deskApi.questions(officeId).then((q) => setList(newestFirst(q))).catch((e) => setError(errorText(e, { fallbackKey: "desk.loadError" }))); }, [officeId]);
  useEffect(load, [load]);
  const shown = filterQuestions(list ?? [], filter);
  return (
    <section data-testid="desk-questions" className="grid gap-3">
      <h2 className="text-[15px] font-semibold text-ink">{t("desk.q.title")}</h2>
      <div role="tablist" className="flex flex-wrap gap-1.5">
        {DESK_FILTERS.map((f) => (
          <button key={f} type="button" role="tab" aria-selected={filter === f} data-testid={`desk-filter-${f}`} onClick={() => setFilter(f)}
            className={`rounded-full border px-3 py-1 text-[12px] font-semibold ${filter === f ? "border-accent bg-accent-soft text-accent" : "border-line text-ink2 hover:text-ink"}`}>
            {f === "all" ? t("desk.filter.all") : t(statusKey(f))}
          </button>
        ))}
      </div>
      {error && <p role="alert" className="text-sm font-semibold text-red-600">{error}</p>}
      {list && shown.length === 0 && <p className="text-[13px] text-mute">{t("desk.q.empty")}</p>}
      <ul className="grid gap-2">{shown.map((q) => <QuestionRow key={q.id} q={q} officeId={officeId} onChanged={load} />)}</ul>
    </section>
  );
}

function QuestionRow({ q, officeId, onChanged }: { q: DeskQuestion; officeId: string; onChanged: () => void }) {
  const { t } = useT();
  const [reply, setReply] = useState("");
  const [wrongOpen, setWrongOpen] = useState(false);
  const [note, setNote] = useState("");
  const [makeCase, setMakeCase] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await fn(); setWrongOpen(false); onChanged(); }
    catch (e) { setError(errorText(e, { fallbackKey: "desk.q.error" })); }
    finally { setBusy(false); }
  };
  return (
    <li data-testid="desk-q" data-status={q.status} className="rounded-[10px] border border-line px-3 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-mute">
        <span className="font-semibold text-ink2">{t("desk.q.by", { name: q.asker_name || "—" })}</span>
        <span>{fmtDateTime(q.created_at)}</span>
      </div>
      <p className="mt-1 text-[13.5px] text-ink">{q.text}</p>
      <p className="mt-1 text-[11.5px] font-semibold text-accent">{t(statusKey(q.status))}{q.status === "escalated" ? ` · ${t(reasonKey(q.reason))}` : ""}</p>
      {q.answer && <p className="mt-1 whitespace-pre-wrap text-[13px] leading-relaxed text-ink2">{q.answer}</p>}
      {q.cites.length > 0 && <p className="mt-0.5 text-[11.5px] text-mute">{t("desk.sources", { names: q.cites.join(", ") })}</p>}
      {q.status === "answered_person" && q.answered_by_name && <p className="text-[11.5px] text-mute">{t("desk.answeredBy", { name: q.answered_by_name })}</p>}
      {q.status === "escalated" && (
        <div className="mt-2 grid gap-1.5">
          <textarea data-testid="desk-reply" value={reply} onChange={(e) => setReply(e.target.value)} rows={3} placeholder={t("desk.q.answerPlaceholder")} className={`${inputCls} resize-none`} />
          <div><button type="button" data-testid="desk-reply-send" disabled={busy || !canAnswer(reply)} onClick={() => void run(() => deskApi.answer(officeId, q.id, reply.trim()))} className={btnPrimary}>{t("desk.q.answer")}</button></div>
        </div>
      )}
      {q.status === "answered_agent" && (q.wrong ? (
        <p data-testid="desk-wrong-done" className="mt-1 text-[12px] font-semibold text-ink2">{t("desk.q.wrongSent")}{q.case_id ? ` · ${t("desk.q.caseMade")}` : ""}</p>
      ) : wrongOpen ? (
        <div className="mt-2 grid gap-1.5">
          <textarea data-testid="desk-wrong-note" value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={600} placeholder={t("desk.q.wrongNote")} className={`${inputCls} resize-none`} />
          <label className="flex items-center gap-2 text-[12px] text-ink2"><input type="checkbox" checked={makeCase} onChange={(e) => setMakeCase(e.target.checked)} />{t("desk.q.makeCase")}</label>
          <div className="flex gap-2">
            <button type="button" data-testid="desk-wrong-send" disabled={busy} onClick={() => void run(() => deskApi.wrong(officeId, q.id, note.trim(), makeCase))} className={btnPrimary}>{t("desk.q.wrongSend")}</button>
            <button type="button" onClick={() => setWrongOpen(false)} className={btnGhost}>{t("desk.q.cancel")}</button>
          </div>
        </div>
      ) : (
        <button type="button" data-testid="desk-wrong" onClick={() => setWrongOpen(true)} className="mt-1 text-[12px] font-semibold text-accent hover:underline">{t("desk.q.wrong")}</button>
      ))}
      {error && <p role="alert" className="mt-1 text-[12px] font-semibold text-red-600">{error}</p>}
    </li>
  );
}
