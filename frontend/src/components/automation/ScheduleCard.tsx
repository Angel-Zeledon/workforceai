"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { myTasksApi, type OfficeChoice } from "@/lib/automationApi";
import { useAssistForm } from "@/lib/uiActions/useAssistForm";
import { whenParts, weekdayKey, type Proposal } from "@/lib/automationLogic";

// The card the assistant shows when somebody asks for something that repeats («cada lunes a las 9 mándame el resumen de
// ventas»): what, when, where the result lands and who does it. Nothing is saved until the person confirms. Self-contained:
// the chat only needs <ScheduleFromText text={message} /> under a message that looks like a recurring request.

const input = "w-full rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent";
const primary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const ghost = "rounded-md border border-line-strong px-3 py-1.5 text-[13px] font-medium text-ink2 hover:bg-panel2";

function browserZone(): string { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; } catch { return "UTC"; } }

/** Asks the server whether the sentence is a recurring request and, if it is, shows the card. Shows nothing otherwise. */
export function ScheduleFromText({ text, onSaved, onDismiss }: { text: string; onSaved?: () => void; onDismiss?: () => void }) {
  const [state, setState] = useState<{ proposal: Proposal; offices: OfficeChoice[] } | null>(null);
  useEffect(() => {
    let live = true;
    myTasksApi.propose(text, browserZone()).then((r) => { if (live && r.proposal) setState({ proposal: r.proposal, offices: r.offices ?? [] }); }).catch(() => { /* not a schedule: nothing to show */ });
    return () => { live = false; };
  }, [text]);
  if (!state) return null;
  return <ScheduleCard proposal={state.proposal} offices={state.offices} onSaved={() => { setState(null); onSaved?.(); }} onDismiss={() => { setState(null); onDismiss?.(); }} />;
}

export function ScheduleCard({ proposal, offices, onSaved, onDismiss }: { proposal: Proposal; offices: OfficeChoice[]; onSaved: () => void; onDismiss: () => void }) {
  const { t } = useT();
  const [title, setTitle] = useState(proposal.title);
  const [instruction, setInstruction] = useState(proposal.instruction);
  const [time, setTime] = useState(`${String(proposal.when.hour).padStart(2, "0")}:${String(proposal.when.minute).padStart(2, "0")}`);
  const [office, setOffice] = useState(offices.find((o) => o.id !== "general")?.id ?? offices[0]?.id ?? "general");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [done, setDone] = useState(false);

  const when = whenParts({ ...proposal.when, hour: Number(time.slice(0, 2)) || 0, minute: Number(time.slice(3, 5)) || 0 });
  const days = (when.vars.days as string | undefined)?.split(",").filter(Boolean).map((d) => t(weekdayKey(Number(d)))).join(", ") ?? "";
  const cron = (() => { // the time is the only thing the card lets you move; the days stay as asked
    const f = proposal.cron.split(" ");
    if (proposal.when.kind === "hourly") return proposal.cron;
    return `${Number(time.slice(3, 5)) || 0} ${Number(time.slice(0, 2)) || 0} ${f.slice(2).join(" ")}`;
  })();

  async function confirm() {
    setBusy(true); setErr("");
    try {
      await myTasksApi.create({ title: title.trim(), instruction: instruction.trim(), cron, timezone: proposal.timezone, office_id: office, destination: { kind: "chat" } });
      setDone(true); onSaved();
    } catch (e) { setErr(errorText(e, { fallbackKey: "auto.task.err.save" })); } finally { setBusy(false); }
  }
  const hi = useAssistForm("scheduled-task", {
    enabled: !done,
    values: { title, instruction, time, office },
    set: {
      title: (v) => setTitle(v.slice(0, 120)), instruction: (v) => setInstruction(v.slice(0, 2000)),
      time: (v) => { const m = /^(\d{1,2}):(\d{2})$/.exec(v.trim()); if (m && Number(m[1]) < 24 && Number(m[2]) < 60) setTime(`${m[1].padStart(2, "0")}:${m[2]}`); },
      office: (v) => { if (offices.some((o) => o.id === v)) setOffice(v); },
    },
    options: { office: offices.map((o) => ({ value: o.id, label: o.name })) },
    actions: { confirm },
  });
  if (done) return null;
  return (
    <div className="my-2 rounded-[10px] border border-line-strong bg-panel p-3.5 shadow-sm" data-testid="schedule-card">
      <div className="mb-2 text-[13px] font-semibold text-ink">{t("auto.card.title")}</div>
      <label className="mb-2 block text-[12px] text-ink2">{t("auto.card.what")}
        <input className={`${input} mt-1 ${hi("title")}`} value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="mb-2 block text-[12px] text-ink2">{t("auto.card.instruction")}
        <textarea className={`${input} mt-1 min-h-[56px] ${hi("instruction")}`} value={instruction} maxLength={2000} onChange={(e) => setInstruction(e.target.value)} />
      </label>
      <div className="mb-2 flex flex-wrap items-end gap-3 text-[12px] text-ink2">
        <div>
          <div>{t("auto.card.when")}</div>
          <div className="mt-1 text-[13px] font-medium text-ink">{t(when.key, { ...when.vars, days })}</div>
        </div>
        <label>{t("auto.card.time")}
          <input type="time" className={`${input} mt-1 w-[110px] ${hi("time")}`} value={time} onChange={(e) => setTime(e.target.value)} />
        </label>
        <div>
          <div>{t("auto.card.zone")}</div>
          <div className="mt-1 text-[13px] text-ink">{proposal.timezone}</div>
        </div>
      </div>
      {offices.length > 1 && (
        <label className="mb-2 block text-[12px] text-ink2">{t("auto.card.office")}
          <select className={`${input} mt-1 ${hi("office")}`} value={office} onChange={(e) => setOffice(e.target.value)}>
            {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </label>
      )}
      <div className="mb-3 text-[12px] text-ink2">{t("auto.card.lands")}</div>
      {err && <div role="alert" className="mb-2 text-[12.5px] text-danger">{err}</div>}
      <div className="flex gap-2">
        <button type="button" className={primary} disabled={busy || !title.trim() || !instruction.trim()} onClick={confirm} data-testid="schedule-confirm">{t("auto.card.confirm")}</button>
        <button type="button" className={ghost} onClick={onDismiss}>{t("auto.card.dismiss")}</button>
      </div>
    </div>
  );
}
