"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { salesApi, type Alert } from "@/lib/salesApi";
import { clockState, inboxOrder, remainingParts, type ClockState, type SalesCase, type SalesClock } from "@/lib/salesLogic";
import { Btn, Empty, Loading, timeAgo } from "../../ui";
import { Badge, card, field, FilePick, Notice, Section, useRun } from "./shared";

const STATUSES = ["open", "pending", "on_hold", "solved", "closed"] as const;
const PRIORITIES = ["urgent", "high", "normal", "low"] as const;
const tone: Record<ClockState, "ok" | "warn" | "err" | "mute" | "accent"> = { ok: "ok", warning: "warn", breached: "err", paused: "mute", done: "mute", none: "mute" };

/** The SLA clock of a case in words: «Respuesta en 2 h», «Vencido hace 40 min», «En pausa: esperando al cliente». */
export function ClockBadge({ label, c, now }: { label: string; c: SalesClock; now: number }) {
  const { t } = useT();
  const st = clockState(c, now);
  if (st === "none") return null;
  let text: string;
  if (st === "done") text = t("sv.clock.done");
  else if (st === "paused") text = t("sv.clock.paused");
  else { const p = remainingParts(c, now); text = t(p.late ? "sv.clock.late" : "sv.clock.left", { n: p.n, unit: t(`sv.unit.${p.unit}`) }); }
  return <span data-testid="sv-clock" data-state={st}><Badge tone={tone[st]}>{label}: {text}</Badge></span>;
}

/** «Casos»: the inbox of the department with the SLA clock of each case, the conversation, who owns it and, always at hand,
 *  «Hablar con una persona», which hands the case over with a summary. The server decides who sees a case. */
export function CasesPanel({ office, canManage }: { office: string; canManage: boolean }) {
  const { t } = useT();
  const me = useSession((s) => s.user?.id) ?? "";
  const [rows, setRows] = useState<SalesCase[] | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [open, setOpen] = useState("");
  const [adding, setAdding] = useState(false);
  const { busy, err, run, setErr } = useRun();
  const now = Date.now();

  const load = useCallback(() => {
    salesApi.cases(office).then((r) => { setRows(r); setErr(null); }).catch((e) => { setErr(e); setRows((x) => x ?? []); });
    salesApi.alerts(office).then(setAlerts).catch(() => setAlerts([]));
  }, [office, setErr]);
  useEffect(() => { load(); const id = setInterval(load, 60000); return () => clearInterval(id); }, [load]);

  const ordered = useMemo(() => inboxOrder(rows ?? [], now), [rows, now]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div data-testid="sv-cases">
      <Notice err={err} onRetry={load} />
      {alerts.length > 0 && (
        <div role="status" className="mb-3 rounded-[10px] border border-amber-500/40 bg-amber-500/10 p-3 text-[12.5px] text-ink2">
          {t("sv.alerts", { n: alerts.length })} {alerts.slice(0, 4).map((a) => `${a.number} (${t(a.kind === "breach" ? "sv.alert.breach" : "sv.alert.warning")})`).join(", ")}
        </div>
      )}
      <Section title={t("sv.cases.title")} hint={t("sv.cases.hint")}
        actions={<>
          {canManage && <FilePick label={t("sv.cases.import")} onFile={(f) => void run("imp", () => salesApi.importCases(office, f), load)} disabled={busy === "imp"} />}
          <Btn kind="primary" data-testid="sv-case-new" onClick={() => setAdding(!adding)}>{t("sv.cases.new")}</Btn>
        </>}>
        {adding && <NewCase office={office} onDone={() => { setAdding(false); load(); }} />}
        {rows === null ? <Loading /> : ordered.length === 0 ? <Empty>{t("sv.cases.empty")}</Empty> : (
          <ul className="space-y-2">
            {ordered.map((c) => (
              <li key={c.id} data-testid={`sv-case-${c.id}`} className={`${card} ${c.needs_person ? "border-accent" : ""}`}>
                <button type="button" className="block w-full text-left" onClick={() => setOpen(open === c.id ? "" : c.id)}>
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px]">
                    <span className="font-semibold text-ink">{c.number}</span>
                    <Badge tone="accent">{t(`sv.status.${c.status}`)}</Badge>
                    <Badge tone={c.priority === "urgent" ? "err" : c.priority === "high" ? "warn" : "mute"}>{t(`sv.priority.${c.priority}`)}</Badge>
                    {c.needs_person && <Badge tone="accent">{t("sv.case.person")}</Badge>}
                    <ClockBadge label={t("sv.clock.first")} c={c.first_response} now={now} />
                    <ClockBadge label={t("sv.clock.resolution")} c={c.resolution} now={now} />
                    <span className="ml-auto text-mute">{timeAgo(c.updated_at)}</span>
                  </div>
                  <div className="mt-1 break-words text-[13.5px] font-semibold text-ink [overflow-wrap:anywhere]">{c.customer}: {c.subject}</div>
                </button>
                {open === c.id && <CaseDetail office={office} c={c} me={me} canManage={canManage} onChanged={load} />}
              </li>
            ))}
          </ul>
        )}
      </Section>
      {canManage && <SlaSettings office={office} />}
    </div>
  );
}

function NewCase({ office, onDone }: { office: string; onDone: () => void }) {
  const { t } = useT();
  const { busy, err, run } = useRun();
  const [f, setF] = useState({ customer: "", subject: "", message: "", priority: "normal", channel: "email" });
  return (
    <div className={`${card} mb-3 space-y-2`}>
      <Notice err={err} />
      <div className="grid gap-2 sm:grid-cols-2">
        <input className={field} placeholder={t("sv.case.customer")} value={f.customer} onChange={(e) => setF({ ...f, customer: e.target.value })} />
        <input className={field} placeholder={t("sv.case.subject")} value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} />
      </div>
      <textarea className={field} rows={3} placeholder={t("sv.case.message")} value={f.message} onChange={(e) => setF({ ...f, message: e.target.value })} />
      <div className="flex flex-wrap items-center gap-2">
        <select className={`${field} !w-auto`} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })}>{PRIORITIES.map((p) => <option key={p} value={p}>{t(`sv.priority.${p}`)}</option>)}</select>
        <select className={`${field} !w-auto`} value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })}>
          {["email", "chat", "phone", "portal"].map((c) => <option key={c} value={c}>{t(`sv.channel.${c}`)}</option>)}
        </select>
        <Btn kind="primary" disabled={busy !== "" || !f.customer.trim() || !f.subject.trim()} onClick={() => void run("new", () => salesApi.openCase(office, f), onDone)}>{t("sv.case.open")}</Btn>
      </div>
    </div>
  );
}

function CaseDetail({ office, c, me, canManage, onChanged }: { office: string; c: SalesCase; me: string; canManage: boolean; onChanged: () => void }) {
  const { t } = useT();
  const { busy, err, run } = useRun();
  const [text, setText] = useState("");
  const [why, setWhy] = useState("");
  const [asking, setAsking] = useState(false);
  const closed = c.status === "solved" || c.status === "closed";
  return (
    <div className="mt-3 space-y-3 border-t border-line pt-3 text-[12.5px]">
      <Notice err={err} />
      {c.handoff && (
        <div className="rounded-lg bg-accent-soft p-2.5 text-ink2" data-testid="sv-handoff">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-accent">{t("sv.handoff.title")}</div>
          <p className="whitespace-pre-wrap break-words">{c.handoff.summary}</p>
        </div>
      )}
      <ul className="max-h-64 space-y-1.5 overflow-y-auto">
        {c.messages.map((m, i) => (
          <li key={i} className={`rounded-lg p-2 ${m.from === "customer" ? "bg-panel2" : "bg-accent-soft/50"}`}>
            <span className="font-semibold text-ink">{t(`sv.from.${m.from}`)}</span> <span className="text-mute">{timeAgo(m.at)}</span>
            <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{m.text}</p>
          </li>
        ))}
      </ul>
      {!closed && (
        <div className="space-y-2">
          <textarea className={field} rows={2} value={text} placeholder={t("sv.case.reply")} onChange={(e) => setText(e.target.value)} />
          <div className="flex flex-wrap items-center gap-2">
            <Btn kind="primary" disabled={busy !== "" || !text.trim()} onClick={() => void run("say", () => salesApi.say(office, c.id, text), () => { setText(""); onChanged(); })}>{t("sv.case.send")}</Btn>
            <select className={`${field} !w-auto`} aria-label={t("sv.case.status")} value={c.status === "new" || c.status === "person" ? "open" : c.status}
              onChange={(e) => void run("st", () => salesApi.setStatus(office, c.id, e.target.value), onChanged)}>
              {STATUSES.map((s) => <option key={s} value={s}>{t(`sv.status.${s}`)}</option>)}
            </select>
            {c.owner_id !== me && me && <Btn disabled={busy !== ""} onClick={() => void run("me", () => salesApi.assign(office, c.id, me), onChanged)}>{t("sv.case.mine")}</Btn>}
            {/* always visible: the case goes to a person with the summary of what happened */}
            {!c.needs_person && <Btn data-testid="sv-human" onClick={() => setAsking(!asking)}>{t("sv.human")}</Btn>}
          </div>
          {asking && (
            <div className="space-y-2 rounded-lg border border-line p-2.5">
              <input className={field} value={why} placeholder={t("sv.human.why")} onChange={(e) => setWhy(e.target.value)} />
              <Btn kind="primary" disabled={busy !== ""} onClick={() => void run("hu", () => salesApi.human(office, c.id, why), () => { setAsking(false); onChanged(); })}>{t("sv.human.send")}</Btn>
            </div>
          )}
        </div>
      )}
      {closed && <Survey office={office} c={c} canManage={canManage} onChanged={onChanged} />}
    </div>
  );
}

/** After a case is solved: ask CSAT or NPS (the customer answers; a person may type the answer they heard). */
function Survey({ office, c, onChanged }: { office: string; c: SalesCase; canManage: boolean; onChanged: () => void }) {
  const { t } = useT();
  const { busy, err, run } = useRun();
  const [score, setScore] = useState("");
  const [sid, setSid] = useState("");
  return (
    <div className="space-y-2">
      <Notice err={err} />
      {!sid ? (
        <div className="flex flex-wrap gap-2">
          <Btn disabled={busy !== ""} onClick={() => void run("a", async () => { setSid((await salesApi.askSurvey(office, c.id, "csat")).id); })}>{t("sv.survey.ask.csat")}</Btn>
          <Btn disabled={busy !== ""} onClick={() => void run("b", async () => { setSid((await salesApi.askSurvey(office, c.id, "nps")).id); })}>{t("sv.survey.ask.nps")}</Btn>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <input className={`${field} !w-24`} inputMode="numeric" value={score} placeholder="0-10" onChange={(e) => setScore(e.target.value.replace(/\D/g, ""))} />
          <Btn kind="primary" disabled={busy !== "" || score === ""} onClick={() => void run("c", () => salesApi.answerSurvey(office, sid, Number(score), ""), () => { setSid(""); setScore(""); onChanged(); })}>{t("sv.survey.save")}</Btn>
        </div>
      )}
    </div>
  );
}

const MINUTES: Record<string, string> = { urgent: "u", high: "h", normal: "n", low: "l" };

/** The response targets by priority and how long before a due time the warning goes out. The calendar (business hours and
 *  holidays by country) is shown; the days the company does not work are managed in «Calendario». */
function SlaSettings({ office }: { office: string }) {
  const { t } = useT();
  const { busy, err, run, setErr } = useRun();
  const [pol, setPol] = useState<Awaited<ReturnType<typeof salesApi.sla>> | null>(null);
  useEffect(() => { salesApi.sla(office).then(setPol).catch((e) => setErr(e)); }, [office, setErr]);
  if (!pol) return null;
  const set = (p: string, k: "first_response_min" | "resolution_min", v: string) => {
    const n = Math.max(0, Math.round(Number(v) || 0));
    setPol({ ...pol, policy: { ...pol.policy, targets: { ...pol.policy.targets, [p]: { ...pol.policy.targets[p], [k]: n } } } });
  };
  return (
    <Section title={t("sv.sla.title")} help="sla" hint={t("sv.sla.hint", { name: pol.calendar.name })}>
      <Notice err={err} />
      <div className={card}>
        <div className="grid grid-cols-[auto_1fr_1fr] items-center gap-2 text-[12.5px]">
          <span />
          <span className="font-semibold text-mute">{t("sv.sla.first")}</span>
          <span className="font-semibold text-mute">{t("sv.sla.resolution")}</span>
          {PRIORITIES.map((p) => (
            <div key={p} className="contents" data-key={MINUTES[p]}>
              <span className="font-semibold text-ink">{t(`sv.priority.${p}`)}</span>
              <input className={field} inputMode="numeric" aria-label={`${t(`sv.priority.${p}`)} ${t("sv.sla.first")}`} value={pol.policy.targets[p]?.first_response_min ?? 0} onChange={(e) => set(p, "first_response_min", e.target.value)} />
              <input className={field} inputMode="numeric" aria-label={`${t(`sv.priority.${p}`)} ${t("sv.sla.resolution")}`} value={pol.policy.targets[p]?.resolution_min ?? 0} onChange={(e) => set(p, "resolution_min", e.target.value)} />
            </div>
          ))}
        </div>
        <p className="mt-2 text-[11.5px] text-mute">{t("sv.sla.unit")}</p>
        <div className="mt-2"><Btn kind="primary" disabled={busy !== ""} onClick={() => void run("sla", () => salesApi.saveSla(office, pol.policy))}>{t("sv.save")}</Btn></div>
      </div>
    </Section>
  );
}
