"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { opsitApi, type AccessRequest, type Rfc, type Ticket } from "@/lib/opsitApi";
import { accessKindKey, accessStatusKey, completenessKey, handoffReason, priorityKey, rfcStatusKey, slaTone, ticketStatusKey, warningItemKey } from "@/lib/opsitLogic";
import type { DeptOffice } from "@/lib/departmentHomeLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Card, Loaded, Pill, PersonSelect, dayOf, useLoad, when } from "./ui";
import { MetricsPanel } from "./OpsTab";

const SUBS = ["desk", "access", "changes", "inventory", "metrics"] as const;
type Sub = (typeof SUBS)[number];

/** «TI» of «Mi departamento»: the IT window with its SLA, joiner/mover/leaver access with evidence and the roles matrix,
 *  change windows and the CAB, the asset and license inventory, and the success metrics of the area. */
export function ItTab({ office }: { office: DeptOffice }) {
  const { t } = useT();
  const [sub, setSub] = useState<Sub>("desk");
  void office;
  return (
    <div className="grid gap-3" data-testid="dept-it">
      <div className="flex flex-wrap gap-2">
        {SUBS.map((k) => (
          <button key={k} type="button" onClick={() => setSub(k)} data-testid={`it-sub-${k}`}
            className={`min-h-9 rounded-full border px-3 text-[12.5px] font-semibold ${sub === k ? "border-accent bg-accent-soft text-accent" : "border-line text-ink2"}`}>{t(`oi.it.${k}`)}</button>
        ))}
      </div>
      {sub === "desk" && <Desk />}
      {sub === "access" && <Access />}
      {sub === "changes" && <Changes />}
      {sub === "inventory" && <Inventory />}
      {sub === "metrics" && <MetricsPanel load={() => opsitApi.metricsIt()} />}
    </div>
  );
}

function Desk() {
  const { t, locale } = useT();
  const s = useLoad(() => opsitApi.tickets(), []);
  const [sel, setSel] = useState<Ticket | null>(null);
  const [text, setText] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [ho, setHo] = useState<{ profile: string; id?: string; title: string; description: string; ref: string; call?: string } | null>(null);
  const run = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); s.reload(); if (sel) setSel(await opsitApi.ticket(sel.id)); } catch (e) { setErr(e); } };

  return (
    <div className="grid gap-3">
      <Card title={t("oi.desk.title")} hint={t("oi.desk.hint")} testid="it-tickets">
        <ErrorNote err={err} />
        <Loaded s={s}>{(d) => (d.tickets.length === 0 ? <p className="text-[13px] text-mute">{t("oi.desk.none")}</p> : (
          <ul className="grid gap-1.5">{d.tickets.map((x) => (
            <li key={x.id}>
              <button type="button" onClick={async () => setSel(await opsitApi.ticket(x.id))} className="flex w-full flex-wrap items-center justify-between gap-2 rounded-md border border-line px-2 py-1.5 text-left text-[13px]">
                <span className="min-w-0 truncate"><strong>{x.title}</strong> · {x.requester_name}</span>
                <span className="flex items-center gap-1.5"><Pill tone="mute">{t(priorityKey(x.priority))}</Pill><Pill tone="mute">{t(ticketStatusKey(x.status))}</Pill>
                  <Pill tone={slaTone(x.sla)}>{x.sla.stopped ? t("oi.desk.paused") : x.sla.resolve_breached ? t("oi.desk.late") : t("oi.desk.due", { when: when(x.sla.resolve_due, locale) })}</Pill></span>
              </button>
            </li>
          ))}</ul>
        ))}</Loaded>
      </Card>
      {sel && (
        <Card title={sel.title} hint={sel.description} testid="it-ticket">
          {sel.notes.map((n, i) => <p key={i} className={`rounded-md px-2 py-1 text-[13px] ${n.internal ? "bg-amber-500/10" : "bg-panel2"}`}>{n.internal ? `${t("oi.desk.internal")}: ` : ""}{n.text}</p>)}
          <textarea className={inputCls} value={text} onChange={(e) => setText(e.target.value)} placeholder={t("oi.desk.reply")} />
          <div className="flex flex-wrap gap-2">
            <button type="button" className={btnPrimary} disabled={!text.trim()} onClick={() => void run(async () => { await opsitApi.note(sel.id, text, false); setText(""); })}>{t("oi.desk.send")}</button>
            {sel.working && <button type="button" className={btnGhost} disabled={!text.trim()} onClick={() => void run(async () => { await opsitApi.note(sel.id, text, true); setText(""); })}>{t("oi.desk.internalNote")}</button>}
            {sel.working && ["in_progress", "waiting_requester", "resolved"].map((st) => <button key={st} type="button" className={btnGhost} onClick={() => void run(() => opsitApi.setStatus(sel.id, st))}>{t(ticketStatusKey(st))}</button>)}
            {sel.working && !sel.itsm_ref && <button type="button" className={btnGhost} onClick={() => setHo({ profile: "servicenow", id: sel.id, title: sel.title, description: [sel.description, ...sel.notes.filter((n) => !n.internal).map((n) => n.text)].join("\n"), ref: "" })} data-testid="it-handoff-open">{t("oi.desk.handoff")}</button>}
            {sel.itsm_ref && <Pill tone="ok">{t("oi.desk.inItsm", { ref: sel.itsm_ref })}</Pill>}
          </div>
        </Card>
      )}
      {ho && <Handoff ho={ho} setHo={setHo} onDone={() => { setHo(null); s.reload(); }} />}
    </div>
  );
}

/** The ticket handed to the company's ITSM: the text is written, the person reads it and confirms it; that confirmation is the
 *  approval. If the connection with the ITSM is active and allowed to write, the ticket is created there through the gateway and
 *  its number is kept; if not, the screen says why (a code, written in plain words) and the person records the number by hand. */
function Handoff({ ho, setHo, onDone }: { ho: { profile: string; id?: string; title: string; description: string; ref: string; call?: string }; setHo: (h: typeof ho | null) => void; onDone: () => void }) {
  const { t } = useT();
  const [step, setStep] = useState<"draft" | "ready" | "manual" | "created">("draft");
  const [hid, setHid] = useState("");
  const [tool, setTool] = useState("");
  const [tools, setTools] = useState("");
  const [reason, setReason] = useState("");
  const [made, setMade] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function prepare() {
    setErr(null);
    try {
      const list = tools.split(/[\n,]+/).map((x) => x.trim()).filter(Boolean).map((name) => ({ name, description: "" }));
      const h = await opsitApi.prepareHandoff({ profile: ho.profile, ticket_id: ho.id, tools: list, title: ho.title, summary: ho.description, impact: 2, urgency: 2 });
      setHid(h.id); setTool(h.call?.tool ?? ""); setHo({ ...ho, title: h.title, description: h.description }); setStep("ready");
    } catch (e) { setErr(e); }
  }
  async function create() {
    setErr(null); setBusy(true);
    try {
      await opsitApi.confirmHandoff(hid, ho.title, ho.description);
      const h = await opsitApi.sendHandoff(hid);
      if (h.status === "sent") { setMade(h.itsm_ref ?? ""); setStep("created"); } else { setReason(handoffReason(h.send_reason)); setStep("manual"); }
    } catch (e) { setErr(e); } finally { setBusy(false); }
  }
  async function record() { setErr(null); try { await opsitApi.sentHandoff(hid, ho.ref); onDone(); } catch (e) { setErr(e); } }
  return (
    <Card title={t("oi.ho.title")} hint={t("oi.ho.hint")} testid="it-handoff">
      <select className={inputCls} value={ho.profile} disabled={step !== "draft"} onChange={(e) => setHo({ ...ho, profile: e.target.value })}><option value="servicenow">ServiceNow</option><option value="jira_service_management">Jira Service Management</option><option value="freshservice">Freshservice</option></select>
      {step === "draft" && <textarea className={inputCls} value={tools} onChange={(e) => setTools(e.target.value)} placeholder={t("oi.ho.tools")} />}
      {step !== "created" && <input className={inputCls} value={ho.title} disabled={step === "manual"} onChange={(e) => setHo({ ...ho, title: e.target.value })} />}
      {step !== "created" && <textarea className={`${inputCls} min-h-28`} value={ho.description} disabled={step === "manual"} onChange={(e) => setHo({ ...ho, description: e.target.value })} />}
      <ErrorNote err={err} />
      {step === "draft" && <button type="button" className={btnPrimary} onClick={() => void prepare()}>{t("oi.ho.prepare")}</button>}
      {step === "ready" && (
        <>
          <p className="rounded-md bg-accent-soft px-2 py-1.5 text-[12.5px] text-accent">{t("oi.ho.approval", { tool })}</p>
          <button type="button" className={btnPrimary} disabled={busy} onClick={() => void create()} data-testid="it-handoff-create">{t("oi.ho.confirmCreate")}</button>
        </>
      )}
      {step === "manual" && (
        <>
          <p className="rounded-md bg-amber-500/10 px-2 py-1.5 text-[12.5px] text-amber-800" data-testid="it-handoff-manual">{t(reason)} {t("oi.ho.manualNext")}</p>
          <input className={inputCls} value={ho.ref} onChange={(e) => setHo({ ...ho, ref: e.target.value })} placeholder={t("oi.ho.ref")} />
          <button type="button" className={btnPrimary} disabled={!ho.ref.trim()} onClick={() => void record()}>{t("oi.ho.recordSent")}</button>
        </>
      )}
      {step === "created" && (
        <>
          <p className="rounded-md bg-accent-soft px-2 py-1.5 text-[13px] text-accent" data-testid="it-handoff-created">{made ? t("oi.ho.created", { ref: made }) : t("oi.ho.createdNoRef")}</p>
          {!made && <input className={inputCls} value={ho.ref} onChange={(e) => setHo({ ...ho, ref: e.target.value })} placeholder={t("oi.ho.ref")} />}
          <button type="button" className={btnPrimary} disabled={!made && !ho.ref.trim()} onClick={() => (made ? onDone() : void record())}>{made ? t("oi.ho.done") : t("oi.ho.recordSent")}</button>
        </>
      )}
    </Card>
  );
}

function Access() {
  const { t, locale } = useT();
  const r = useLoad(() => opsitApi.accessRequests(), []);
  const g = useLoad(() => opsitApi.ghosts(), []);
  const d = useLoad(() => opsitApi.drift(), []);
  const tp = useLoad(() => opsitApi.templates(), []);
  const [err, setErr] = useState<unknown>(null);
  const [ev, setEv] = useState<Record<string, string>>({});
  const [scope, setScope] = useState("position");
  const [key, setKey] = useState("");
  const [items, setItems] = useState("");
  const [subject, setSubject] = useState("");
  const [sys, setSys] = useState("");
  const act = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); r.reload(); g.reload(); d.reload(); } catch (e) { setErr(e); } };

  const row = (x: AccessRequest) => (
    <li key={x.id} className="grid gap-1 rounded-md border border-line p-2 text-[13px]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span><strong>{x.subject_name}</strong> · {t(accessKindKey(x.kind))}{x.due_at ? ` · ${t("oi.acc.due", { d: dayOf(x.due_at, locale) })}` : ""}</span>
        <Pill tone={x.status === "completed" ? "ok" : x.status === "rejected" || x.status === "cancelled" ? "mute" : "warn"}>{t(accessStatusKey(x.status))}</Pill>
      </div>
      {x.items.map((it, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2">
          <span>{it.action === "revoke" ? t("oi.acc.revoke") : t("oi.acc.grant")} {it.system}{it.level ? ` (${it.level})` : ""}</span>
          {(it.warnings ?? []).map((w) => <Pill key={w} tone="warn">{t(warningItemKey(w))}</Pill>)}
          {it.done ? <Pill tone="ok">{t("oi.acc.done")}</Pill> : x.status === "approved" && (
            <>
              <input className={`${inputCls} max-w-56`} placeholder={t("oi.acc.evidence")} value={ev[`${x.id}${i}`] ?? ""} onChange={(e) => setEv({ ...ev, [`${x.id}${i}`]: e.target.value })} />
              <button type="button" className={btnGhost} disabled={!(ev[`${x.id}${i}`] ?? "").trim()} onClick={() => void act(() => opsitApi.doneAccess(x.id, i, ev[`${x.id}${i}`]))}>{t("oi.acc.markDone")}</button>
            </>
          )}
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        {x.status === "pending_approval" && <button type="button" className={btnPrimary} onClick={() => void act(() => opsitApi.approveAccess(x.id))} data-testid={`it-approve-${x.id}`}>{t("oi.acc.approve")}</button>}
        {x.status === "pending_approval" && x.kind !== "leaver" && <button type="button" className={btnGhost} onClick={() => void act(() => opsitApi.rejectAccess(x.id, t("oi.acc.rejectedBy")))}>{t("oi.acc.reject")}</button>}
        <button type="button" className={btnGhost} onClick={() => opsitApi.evidence(x.id).catch(setErr)}>{t("oi.acc.evidenceCsv")}</button>
      </div>
    </li>
  );

  return (
    <div className="grid gap-3">
      <ErrorNote err={err} />
      <Card title={t("oi.acc.ghosts")} help="jml" hint={t("oi.acc.ghostsHint")} testid="it-ghosts">
        <Loaded s={g}>{(x) => (x.ghosts.length === 0 ? <p className="text-[13px] text-ok">{t("oi.acc.noGhosts")}</p> : x.ghosts.map((p) => <p key={p.subject_id} className="text-[13px] text-err">{p.name}: {p.grants.map((q) => q.system).join(", ")}</p>))}</Loaded>
        <Loaded s={d}>{(x) => (x.drift.length === 0 ? null : <div className="text-[12.5px] text-amber-800"><p className="font-semibold">{t("oi.acc.drift")}</p>{x.drift.map((p, i) => <p key={i}>{p.subject_id}: {p.system}</p>)}</div>)}</Loaded>
      </Card>
      <Card title={t("oi.acc.requests")} hint={t("oi.acc.requestsHint")} testid="it-access">
        <Loaded s={r}>{(x) => (x.requests.length === 0 ? <p className="text-[13px] text-mute">{t("oi.acc.none")}</p> : <ul className="grid gap-2">{x.requests.map(row)}</ul>)}</Loaded>
        <div className="grid gap-2 sm:grid-cols-3">
          <PersonSelect label={t("oi.acc.person")} value={subject} onChange={setSubject} />
          <input className={inputCls} placeholder={t("oi.acc.system")} value={sys} onChange={(e) => setSys(e.target.value)} />
          <button type="button" className={btnPrimary} disabled={!subject || !sys.trim()} onClick={() => void act(async () => { await opsitApi.requestAccess({ kind: "extra", subject_id: subject, items: [{ system: sys.trim(), max_days: 90 }] }); setSys(""); })}>{t("oi.acc.ask")}</button>
        </div>
      </Card>
      <Card title={t("oi.acc.matrix")} hint={t("oi.acc.matrixHint")} testid="it-templates">
        <Loaded s={tp}>{(x) => x.templates.map((tt) => <p key={tt.scope + tt.key} className="text-[13px]"><strong>{tt.label}</strong> · v{tt.version}: {tt.items.map((i) => i.system + (i.critical ? " ⚠" : "")).join(", ")}</p>)}</Loaded>
        <div className="grid gap-2 sm:grid-cols-3">
          <select className={inputCls} value={scope} onChange={(e) => setScope(e.target.value)}><option value="position">{t("oi.acc.scopePosition")}</option><option value="department">{t("oi.acc.scopeDept")}</option></select>
          <input className={inputCls} placeholder={t("oi.acc.key")} value={key} onChange={(e) => setKey(e.target.value)} />
          <textarea className={inputCls} placeholder={t("oi.acc.itemsPh")} value={items} onChange={(e) => setItems(e.target.value)} />
        </div>
        <button type="button" className={`${btnGhost} justify-self-start`} disabled={!key.trim() || !items.trim()} onClick={() => void act(async () => {
          await opsitApi.saveTemplate({ scope, key, label: key, items: items.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const crit = l.endsWith("!"); const [system, level] = l.replace(/!$/, "").split(":").map((x) => x.trim()); return { system, level, critical: crit }; }) });
          tp.reload(); setItems("");
        })}>{t("oi.acc.saveTemplate")}</button>
      </Card>
    </div>
  );
}

function Changes() {
  const { t, locale } = useT();
  const w = useLoad(() => opsitApi.windows(), []);
  const a = useLoad(() => opsitApi.agenda(), []);
  const l = useLoad(() => opsitApi.rfcs(), []);
  const [err, setErr] = useState<unknown>(null);
  const [wk, setWk] = useState("freeze");
  const [wt, setWt] = useState("");
  const [ws, setWs] = useState("");
  const [we, setWe] = useState("");
  const [f, setF] = useState({ title: "", description: "", reason: "", systems: "", plan: "", rollback: "", tests: "", comms: "", risk: "medium", type: "normal", start: "", end: "", emergency_reason: "" });
  const [last, setLast] = useState<Rfc | null>(null);
  const reload = () => { w.reload(); a.reload(); l.reload(); };
  const act = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); reload(); } catch (e) { setErr(e); if (e && typeof e === "object" && "body" in e) setLast(((e as { body?: { rfc?: Rfc } }).body?.rfc) ?? null); } };
  const iso = (v: string) => (v ? new Date(v).toISOString() : undefined);
  const save = () => act(async () => { const r = await opsitApi.saveRfc({ ...f, systems: f.systems.split(",").map((x) => x.trim()).filter(Boolean), start: iso(f.start), end: iso(f.end) }); setLast(r); });
  const field = (k: keyof typeof f, ph: string, long = false) => long
    ? <textarea className={inputCls} placeholder={ph} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
    : <input className={inputCls} placeholder={ph} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />;
  const rfcRow = (x: Rfc) => (
    <li key={x.id} className="grid gap-1 rounded-md border border-line p-2 text-[13px]">
      <div className="flex flex-wrap items-center justify-between gap-2"><strong>{x.title}</strong><span className="flex gap-1"><Pill tone={x.risk === "high" ? "bad" : "mute"}>{t(`oi.rfc.risk.${x.risk}`)}</Pill><Pill tone="mute">{t(rfcStatusKey(x.status))}</Pill></span></div>
      {x.status === "draft" && x.completeness && !x.completeness.ready && <p className="text-amber-800">{[...x.completeness.missing, ...x.completeness.problems].map((c) => t(completenessKey(c))).join(" · ")}</p>}
      <div className="flex gap-2">
        {x.status === "draft" && <button type="button" className={btnPrimary} onClick={() => void act(() => opsitApi.submitRfc(x.id))}>{t("oi.rfc.submit")}</button>}
        {x.status === "submitted" && <><button type="button" className={btnPrimary} onClick={() => void act(() => opsitApi.decideRfc(x.id, true))}>{t("oi.rfc.approve")}</button><button type="button" className={btnGhost} onClick={() => void act(() => opsitApi.decideRfc(x.id, false))}>{t("oi.rfc.reject")}</button></>}
        {x.status === "approved" && <button type="button" className={btnGhost} onClick={() => void act(() => opsitApi.closeRfc(x.id, true, t("oi.rfc.done")))}>{t("oi.rfc.markDone")}</button>}
      </div>
    </li>
  );
  return (
    <div className="grid gap-3">
      <ErrorNote err={err} />
      <Card title={t("oi.win.title")} hint={t("oi.win.hint")} testid="it-windows">
        <Loaded s={w}>{(x) => x.windows.map((y) => (
          <div key={y.id} className="flex items-center justify-between gap-2 text-[13px]"><span><Pill tone={y.kind === "freeze" ? "bad" : "ok"}>{t(`oi.win.${y.kind}`)}</Pill> {y.title} · {dayOf(y.start, locale)} → {dayOf(y.end, locale)}</span>
            <button type="button" className={btnGhost} onClick={() => void act(() => opsitApi.deleteWindow(y.id))}>{t("oi.win.delete")}</button></div>
        ))}</Loaded>
        <div className="grid gap-2 sm:grid-cols-4">
          <select className={inputCls} value={wk} onChange={(e) => setWk(e.target.value)}><option value="freeze">{t("oi.win.freeze")}</option><option value="window">{t("oi.win.window")}</option></select>
          <input className={inputCls} placeholder={t("oi.win.name")} value={wt} onChange={(e) => setWt(e.target.value)} />
          <input className={inputCls} type="datetime-local" value={ws} onChange={(e) => setWs(e.target.value)} />
          <input className={inputCls} type="datetime-local" value={we} onChange={(e) => setWe(e.target.value)} />
        </div>
        <button type="button" className={`${btnGhost} justify-self-start`} disabled={!wt || !ws || !we} onClick={() => void act(() => opsitApi.saveWindow({ kind: wk, title: wt, start: new Date(ws).toISOString(), end: new Date(we).toISOString() }))}>{t("oi.win.add")}</button>
      </Card>
      <Card title={t("oi.cab.title")} help="cab" hint={t("oi.cab.hint")} testid="it-agenda">
        <Loaded s={a}>{(x) => (x.agenda.length === 0 ? <p className="text-[13px] text-mute">{t("oi.cab.none")}</p> : <ul className="grid gap-2">{x.agenda.map(rfcRow)}</ul>)}</Loaded>
      </Card>
      <Card title={t("oi.rfc.title")} hint={t("oi.rfc.hint")} testid="it-rfc">
        <div className="grid gap-2 sm:grid-cols-2">
          {field("title", t("oi.rfc.f.title"))}
          <select className={inputCls} value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })}><option value="normal">{t("oi.rfc.type.normal")}</option><option value="standard">{t("oi.rfc.type.standard")}</option><option value="emergency">{t("oi.rfc.type.emergency")}</option></select>
          {field("description", t("oi.rfc.f.description"), true)}{field("reason", t("oi.rfc.f.reason"), true)}
          {field("systems", t("oi.rfc.f.systems"))}
          <select className={inputCls} value={f.risk} onChange={(e) => setF({ ...f, risk: e.target.value })}><option value="low">{t("oi.rfc.risk.low")}</option><option value="medium">{t("oi.rfc.risk.medium")}</option><option value="high">{t("oi.rfc.risk.high")}</option></select>
          {field("plan", t("oi.rfc.f.plan"), true)}{field("rollback", t("oi.rfc.f.rollback"), true)}{field("tests", t("oi.rfc.f.tests"), true)}{field("comms", t("oi.rfc.f.comms"), true)}
          <input className={inputCls} type="datetime-local" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} aria-label={t("oi.rfc.f.start")} />
          <input className={inputCls} type="datetime-local" value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} aria-label={t("oi.rfc.f.end")} />
          {f.type === "emergency" && field("emergency_reason", t("oi.rfc.f.emergency"), true)}
        </div>
        <button type="button" className={`${btnPrimary} justify-self-start`} disabled={!f.title.trim()} onClick={() => void save()}>{t("oi.rfc.saveDraft")}</button>
        {last && !last.completeness.ready && <p className="text-[12.5px] text-amber-800" data-testid="it-rfc-missing">{[...last.completeness.missing, ...last.completeness.problems].map((c) => t(completenessKey(c))).join(" · ")}</p>}
      </Card>
      <Card title={t("oi.rfc.all")} testid="it-rfcs"><Loaded s={l}>{(x) => <ul className="grid gap-2">{x.rfcs.map(rfcRow)}</ul>}</Loaded></Card>
    </div>
  );
}

function Inventory() {
  const { t } = useT();
  const s = useLoad(() => opsitApi.inventory(), []);
  const [err, setErr] = useState<unknown>(null);
  const [res, setRes] = useState<{ created: number; updated: number; skipped: number } | null>(null);
  const up = async (kind: "assets" | "licenses", f: File | undefined) => {
    if (!f) return;
    setErr(null);
    try { setRes(await (kind === "assets" ? opsitApi.importAssets(f) : opsitApi.importLicenses(f))); s.reload(); } catch (e) { setErr(e); }
  };
  return (
    <div className="grid gap-3">
      <Card title={t("oi.inv.title")} hint={t("oi.inv.hint")} testid="it-inventory">
        <div className="flex flex-wrap gap-2">
          <label className={btnPrimary}>{t("oi.inv.assets")}<input type="file" accept=".csv,text/csv" className="sr-only" onChange={(e) => void up("assets", e.target.files?.[0])} data-testid="it-assets-file" /></label>
          <label className={btnPrimary}>{t("oi.inv.licenses")}<input type="file" accept=".csv,text/csv" className="sr-only" onChange={(e) => void up("licenses", e.target.files?.[0])} /></label>
        </div>
        {res && <p role="status" className="text-[13px] text-accent">{t("oi.inv.result", { c: res.created, u: res.updated, s: res.skipped })}</p>}
        <ErrorNote err={err} />
      </Card>
      <Card title={t("oi.inv.report")} testid="it-inv-report">
        <Loaded s={s}>{(x) => (
          <ul className="grid gap-1 text-[13px]">
            <li>{t("oi.inv.noOwner", { n: x.no_owner.length })}</li><li>{t("oi.inv.ownerLeft", { n: x.owner_left.length })}</li><li>{t("oi.inv.warranty", { n: x.warranty_ending.length })}</li>
            <li>{t("oi.inv.unused", { n: x.unused_licenses.length })}{Object.entries(x.wasted_by_currency ?? {}).map(([c, v]) => ` · ${v} ${c}`).join("")}</li><li>{t("oi.inv.licEnding", { n: x.licenses_ending.length })}</li>
          </ul>
        )}</Loaded>
      </Card>
    </div>
  );
}
