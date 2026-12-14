"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { salesApi, type Complaint, type ComplaintAlert, type Milestone, type Scores, type Survey } from "@/lib/salesApi";
import { money } from "@/lib/salesLogic";
import { Btn, Empty, Loading } from "../../ui";
import { Badge, card, field, FilePick, Notice, Section, useRun } from "./shared";

/** «PROFECO»: each complaint with its fatal dates counted on business days, the draft of the report and the settlement
 *  proposal. Nothing goes out until Legal (and Finance, for money) approve. Dates the platform computed are marked
 *  «revisa con Legal» until Legal confirms them. */
export function ProfecoPanel({ office }: { office: string }) {
  const { t } = useT();
  const [rows, setRows] = useState<Complaint[] | null>(null);
  const [alerts, setAlerts] = useState<ComplaintAlert[]>([]);
  const [adding, setAdding] = useState(false);
  const { busy, err, run, setErr } = useRun();
  const [f, setF] = useState({ file: "", customer: "", claim: "", notified_on: "", claimed_amount: "" });

  const load = useCallback(() => {
    salesApi.complaints(office).then((r) => { setRows(r); setErr(null); }).catch((e) => { setErr(e); setRows((x) => x ?? []); });
    salesApi.complaintAlerts(office).then(setAlerts).catch(() => setAlerts([]));
  }, [office, setErr]);
  useEffect(load, [load]);

  return (
    <div data-testid="sv-profeco">
      <Notice err={err} onRetry={load} />
      {alerts.length > 0 && (
        <div role="status" className="mb-3 rounded-[10px] border border-amber-500/40 bg-amber-500/10 p-3 text-[12.5px] text-ink2">
          {alerts.map((a) => <p key={a.complaint_id + a.label}>{t("sv.pf.alert", { file: a.file, label: a.label, date: a.date, n: a.days_left })}{a.unverified ? ` ${t("sv.pf.checkLegal")}` : ""}</p>)}
        </div>
      )}
      <Section title={t("sv.pf.title")} help="profeco" hint={t("sv.pf.hint")} actions={<Btn kind="primary" onClick={() => setAdding(!adding)}>{t("sv.pf.new")}</Btn>}>
        {adding && (
          <div className={`${card} mb-3 grid gap-2 sm:grid-cols-2`}>
            <input className={field} placeholder={t("sv.pf.file")} value={f.file} onChange={(e) => setF({ ...f, file: e.target.value })} />
            <input className={field} placeholder={t("sv.case.customer")} value={f.customer} onChange={(e) => setF({ ...f, customer: e.target.value })} />
            <input className={field} type="date" aria-label={t("sv.pf.notified")} value={f.notified_on} onChange={(e) => setF({ ...f, notified_on: e.target.value })} />
            <input className={field} inputMode="decimal" placeholder={t("sv.pf.amount")} value={f.claimed_amount} onChange={(e) => setF({ ...f, claimed_amount: e.target.value })} />
            <textarea className={`${field} sm:col-span-2`} rows={2} placeholder={t("sv.pf.claim")} value={f.claim} onChange={(e) => setF({ ...f, claim: e.target.value })} />
            <div className="sm:col-span-2">
              <Btn kind="primary" disabled={busy !== "" || !f.file.trim() || !f.notified_on} onClick={() => void run("new", () => salesApi.newComplaint(office, { ...f, claimed_amount: Number(f.claimed_amount.replace(",", ".")) || 0 }), () => { setAdding(false); load(); })}>{t("sv.pf.register")}</Btn>
            </div>
          </div>
        )}
        {rows === null ? <Loading /> : rows.length === 0 ? <Empty>{t("sv.pf.empty")}</Empty> : <ul className="space-y-2">{rows.map((c) => <Row key={c.id} c={c} office={office} onChanged={load} />)}</ul>}
      </Section>
    </div>
  );
}

function Row({ c, office, onChanged }: { c: Complaint; office: string; onChanged: () => void }) {
  const { t } = useT();
  const { busy, err, run } = useRun();
  const [amount, setAmount] = useState(c.proposal ? String(c.proposal.amount) : "");
  const [terms, setTerms] = useState(c.proposal?.terms ?? "");
  const op = (name: string, extra?: object) => void run(name, () => salesApi.complaintOp(office, c.id, name, extra), onChanged);
  return (
    <li className={card} data-testid={`sv-complaint-${c.id}`}>
      <Notice err={err} />
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        <span className="text-[13.5px] font-semibold text-ink">{c.file}</span>
        <Badge tone="accent">{t(`sv.pf.st.${c.status}`)}</Badge>
        <span className="text-mute">{c.customer}{c.claimed_amount ? ` · ${money(c.claimed_amount)}` : ""}</span>
      </div>
      <ul className="mt-2 space-y-0.5 text-[12.5px]">
        {c.dates.map((d, i) => (
          <li key={i}><span className="font-semibold text-ink">{d.label}</span>: {d.date}{" "}
            {!d.verified && <Badge tone="warn">{t("sv.pf.checkLegal")}</Badge>}</li>
        ))}
      </ul>
      <div className="mt-2 flex flex-wrap gap-2">
        <Btn disabled={busy !== ""} onClick={() => op("draft-report")}>{t("sv.pf.draft")}</Btn>
        <Btn disabled={busy !== ""} onClick={() => op("approve-legal")}>{t("sv.pf.legal")}</Btn>
        <Btn disabled={busy !== ""} onClick={() => op("approve-finance")}>{t("sv.pf.finance")}</Btn>
        <Btn kind="primary" disabled={busy !== ""} onClick={() => op("sent")}>{t("sv.pf.sent")}</Btn>
      </div>
      {c.report_draft && <details className="mt-2"><summary className="cursor-pointer text-[12.5px] font-semibold text-accent">{t("sv.pf.report")}</summary><p className="mt-1 whitespace-pre-wrap text-[12.5px] text-ink2">{c.report_draft}</p></details>}
      <div className="mt-2 grid gap-2 sm:grid-cols-[8rem_1fr_auto]">
        <input className={field} inputMode="decimal" placeholder={t("sv.pf.offer")} value={amount} onChange={(e) => setAmount(e.target.value)} />
        <input className={field} placeholder={t("sv.pf.terms")} value={terms} onChange={(e) => setTerms(e.target.value)} />
        <Btn disabled={busy !== ""} onClick={() => op("proposal", { amount: Number(amount.replace(",", ".")) || 0, currency: "MXN", terms })}>{t("sv.pf.propose")}</Btn>
      </div>
      {c.proposal && <p className="mt-1.5 text-[11.5px] text-mute">{t("sv.pf.approvals", { legal: c.proposal.legal_by ? t("sv.yes") : t("sv.no"), finance: c.proposal.finance_by ? t("sv.yes") : t("sv.no") })}</p>}
    </li>
  );
}

/** «Renovaciones»: the contracts about to end with their T-120, T-90, T-60 and T-30 dates (business days counted), and the
 *  renewal plan with the three teams. Increases or discounts beyond the limit wait for the leader. */
export function RenewalsPanel({ office, canManage }: { office: string; canManage: boolean }) {
  const { t } = useT();
  const [rows, setRows] = useState<Milestone[] | null>(null);
  const { busy, err, run, setErr } = useRun();
  const load = useCallback(() => { salesApi.renewals(office).then((r) => { setRows(r); setErr(null); }).catch((e) => { setErr(e); setRows((x) => x ?? []); }); }, [office, setErr]);
  useEffect(load, [load]);
  const tone = { past: "err", due: "warn", upcoming: "mute" } as const;
  return (
    <div data-testid="sv-renewals">
      <Notice err={err} onRetry={load} />
      <Section title={t("sv.ren.title")} hint={t("sv.ren.hint")} actions={canManage && <FilePick label={t("sv.ren.import")} disabled={busy !== ""} onFile={(f) => void run("imp", () => salesApi.importContracts(office, f), load)} />}>
        {rows === null ? <Loading /> : rows.length === 0 ? <Empty>{t("sv.ren.empty")}</Empty> : (
          <ul className="space-y-1.5">
            {rows.map((m, i) => (
              <li key={i} className={`${card} flex flex-wrap items-center gap-2 text-[12.5px]`}>
                <Badge tone={tone[m.state]}>T-{m.t}</Badge>
                <span className="font-semibold text-ink">{m.customer}</span>
                <span className="text-ink2">{m.date}</span>
                {m.value > 0 && <span className="text-mute">{money(m.value)}</span>}
                <span className="ml-auto text-mute">{t(`sv.ren.${m.state}`)}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

/** «Pronóstico»: the company's own categories and quota, the weekly file loaded against the week before. The file leaves in
 *  the department's own template («Mi plantilla») when one is set for it. */
export function ForecastPanel({ office, canManage }: { office: string; canManage: boolean }) {
  const { t } = useT();
  const { busy, err, run } = useRun();
  const [cfg, setCfg] = useState({ categories: "Compromiso, Probable, Posible", quota: "", period: "", currency: "MXN" });
  const [rep, setRep] = useState<Awaited<ReturnType<typeof salesApi.forecast>> | null>(null);
  return (
    <div data-testid="sv-forecast">
      <Notice err={err} />
      {canManage && (
        <Section title={t("sv.fc.config")} hint={t("sv.fc.configHint")}>
          <div className={`${card} grid gap-2 sm:grid-cols-2`}>
            <input className={`${field} sm:col-span-2`} placeholder={t("sv.fc.categories")} value={cfg.categories} onChange={(e) => setCfg({ ...cfg, categories: e.target.value })} />
            <input className={field} inputMode="decimal" placeholder={t("sv.fc.quota")} value={cfg.quota} onChange={(e) => setCfg({ ...cfg, quota: e.target.value })} />
            <input className={field} placeholder={t("sv.fc.period")} value={cfg.period} onChange={(e) => setCfg({ ...cfg, period: e.target.value })} />
            <div className="sm:col-span-2"><Btn kind="primary" disabled={busy !== ""} onClick={() => void run("cfg", () => salesApi.setForecast(office, cfg.categories.split(",").map((s) => s.trim()).filter(Boolean), Number(cfg.quota.replace(",", ".")) || 0, cfg.period, cfg.currency))}>{t("sv.save")}</Btn></div>
          </div>
        </Section>
      )}
      <Section title={t("sv.fc.title")} hint={t("sv.fc.hint")} actions={canManage && <>
        <FilePick label={t("sv.fc.load")} disabled={busy !== ""} onFile={(f) => void run("ld", async () => setRep(await salesApi.forecast(office, f)))} />
        <FilePick label={t("sv.fc.file")} disabled={busy !== ""} onFile={(f) => void run("fl", () => salesApi.forecastFile(office, f))} />
      </>}>
        {!rep ? <Empty>{t("sv.fc.empty")}</Empty> : (
          <div className={card} data-testid="sv-forecast-report">
            <table className="w-full text-[12.5px]">
              <thead><tr className="text-left text-mute"><th>{t("sv.fc.category")}</th><th>{t("sv.fc.total")}</th><th>{t("sv.fc.change")}</th></tr></thead>
              <tbody>{rep.categories.map((c) => <tr key={c}><td>{c}</td><td>{money(rep.snapshot.totals[c] ?? 0)}</td><td>{money(rep.delta[c] ?? 0)}</td></tr>)}</tbody>
            </table>
            {rep.coverage !== undefined && <p className="mt-2 text-[12.5px] text-ink2">{t("sv.fc.coverage", { n: rep.coverage })}</p>}
            {rep.at_risk.length > 0 && <p className="mt-1 text-[12.5px] text-amber-700">{t("sv.fc.atRisk", { names: rep.at_risk.map((d) => d.name).join(", ") })}</p>}
          </div>
        )}
      </Section>
    </div>
  );
}

/** «Encuestas»: CSAT and NPS of the closed cases; every detractor is assigned to a person with a due date and stays open
 *  until someone writes what was done. */
export function SurveysPanel({ office }: { office: string }) {
  const { t } = useT();
  const [sc, setSc] = useState<Scores | null>(null);
  const [det, setDet] = useState<Survey[] | null>(null);
  const [note, setNote] = useState<Record<string, string>>({});
  const { busy, err, run, setErr } = useRun();
  const load = useCallback(() => {
    salesApi.scores(office).then((r) => { setSc(r); setErr(null); }).catch((e) => setErr(e));
    salesApi.detractors(office).then(setDet).catch(() => setDet([]));
  }, [office, setErr]);
  useEffect(load, [load]);
  return (
    <div data-testid="sv-surveys">
      <Notice err={err} onRetry={load} />
      <Section title={t("sv.sv.title")} hint={t("sv.sv.hint")}>
        {!sc ? <Loading /> : sc.answers < 5 ? <Empty>{t("sv.sv.few", { n: sc.answers })}</Empty> : (
          <div className="grid gap-2 sm:grid-cols-3">
            <div className={card}><div className="text-[11.5px] text-mute">CSAT</div><div className="text-xl font-semibold text-ink">{sc.csat_avg?.toFixed(1) ?? "—"}</div></div>
            <div className={card}><div className="text-[11.5px] text-mute">NPS</div><div className="text-xl font-semibold text-ink">{sc.nps ?? "—"}</div></div>
            <div className={card}><div className="text-[11.5px] text-mute">{t("sv.sv.open")}</div><div className="text-xl font-semibold text-ink">{sc.open_detractors}</div></div>
          </div>
        )}
      </Section>
      <Section title={t("sv.sv.detractors")}>
        {det === null ? <Loading /> : det.length === 0 ? <Empty>{t("sv.sv.noneOpen")}</Empty> : (
          <ul className="space-y-2">
            {det.map((d) => (
              <li key={d.id} className={card}>
                <div className="flex flex-wrap items-center gap-2 text-[12.5px]"><span className="font-semibold text-ink">{d.number}</span><Badge tone="err">{d.score}</Badge>{d.due_at && <span className="text-mute">{t("sv.sv.due", { date: d.due_at.slice(0, 10) })}</span>}</div>
                {d.comment && <p className="mt-1 text-[12.5px] text-ink2">{d.comment}</p>}
                {!d.closed_at && (
                  <div className="mt-2 flex gap-2">
                    <input className={field} placeholder={t("sv.sv.note")} value={note[d.id] ?? ""} onChange={(e) => setNote({ ...note, [d.id]: e.target.value })} />
                    <Btn kind="primary" disabled={busy !== "" || !(note[d.id] ?? "").trim()} onClick={() => void run(d.id, () => salesApi.closeDetractor(office, d.id, note[d.id]), load)}>{t("sv.sv.close")}</Btn>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
