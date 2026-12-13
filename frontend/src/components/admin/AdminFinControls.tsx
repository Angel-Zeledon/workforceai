"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { finControlsApi, type FiscalAnswer } from "@/lib/finControlsApi";
import {
  creditProblem, customerProblem, disclaimerKey, disputeProblem, emptyFiscal, missingKey, problemKey, warningKey, fiscalProblem, invoiceState, needsCompliance, parseCountries, promiseProblem,
  rangeBeforeInterview, resolveProblem, screeningLabel, sortCustomers, sortInvoices, type FinConfig, type FinCustomer, type FinInvoice, type Tone,
} from "@/lib/finControlsLogic";
import { Btn } from "../ui";
import { Field, inputCls, Notice, Panel, useErrText, useLoad } from "./AdminParts";

const today = () => new Date().toISOString().slice(0, 10);
type Msg = { kind: "ok" | "err" | "warn"; text: string } | null;
const toneCls: Record<Tone, string> = { ok: "text-ok", warn: "text-warn", err: "text-err", mute: "text-mute" };

/** Collections, client onboarding and hiring pay transparency: what the system enforces, and the few things a person feeds it. */
export function AdminFinControls() {
  return (
    <div className="space-y-5" data-testid="adm-fincontrols">
      <Collections />
      <Clients />
      <Hiring />
    </div>
  );
}

function useGuard() {
  const errText = useErrText();
  const [msg, setMsg] = useState<Msg>(null);
  const guard = async (fn: () => Promise<void>) => { setMsg(null); try { await fn(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); } };
  return { msg, setMsg, guard };
}

// ---- collections ----

function Collections() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => finControlsApi.receivables());
  const { msg, setMsg, guard } = useGuard();
  const [dInv, setDInv] = useState("");
  const [dCus, setDCus] = useState("");
  const [dWhy, setDWhy] = useState("");
  const [pInv, setPInv] = useState("");
  const [pDate, setPDate] = useState("");
  const [pAmt, setPAmt] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const list = sortInvoices(data?.invoices ?? [], today());
  const open = () => guard(async () => {
    const p = disputeProblem(dInv, dWhy);
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    await finControlsApi.openDispute({ invoice: dInv.trim(), customer: dCus.trim(), reason: dWhy.trim() });
    setDInv(""); setDCus(""); setDWhy(""); setMsg({ kind: "ok", text: t("fin.col.opened") }); reload();
  });
  const promise = () => guard(async () => {
    const p = promiseProblem(pInv, pDate, pAmt, today());
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    await finControlsApi.promise({ invoice: pInv.trim(), customer: "", date: pDate, amount: Number(pAmt) });
    setPInv(""); setPDate(""); setPAmt(""); setMsg({ kind: "ok", text: t("fin.col.promised") }); reload();
  });
  const resolve = (inv: FinInvoice) => guard(async () => {
    const note = notes[inv.id] ?? "";
    const p = resolveProblem(note);
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    await finControlsApi.resolveDispute(inv.id, note.trim());
    setMsg({ kind: "ok", text: t("fin.col.resolved") }); reload();
  });
  const kept = (inv: FinInvoice) => guard(async () => { await finControlsApi.keepPromise(inv.id); setMsg({ kind: "ok", text: t("fin.col.kept") }); reload(); });
  return (
    <Panel title={t("fin.col.title")} body={t("fin.col.body")} testid="fin-collections">
      {err && <Notice kind="err">{err}</Notice>}
      {data && list.length === 0 && <p className="text-[12.5px] text-mute">{t("fin.col.none")}</p>}
      <ul className="space-y-2">
        {list.map((inv) => {
          const st = invoiceState(inv, today());
          return (
            <li key={inv.id} className="rounded-lg border border-line bg-panel2/40 p-3" data-testid={`fin-inv-${inv.id}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span><b className="text-[13px] text-ink">{inv.id}</b> <span className="text-[12px] text-mute">· {inv.customer || t("fin.col.noCustomer")}</span></span>
                <span className={`text-[12px] font-semibold ${st === "dispute" || st === "broken" ? "text-warn" : st === "promise" ? "text-accent" : "text-mute"}`}>{t(`fin.col.state.${st}`)}</span>
              </div>
              {st === "dispute" && inv.dispute && (
                <div className="mt-2 space-y-2">
                  <p className="text-[12.5px] text-mute">{t("fin.col.disputeWhy", { reason: inv.dispute.reason, who: inv.dispute.routed_to })}</p>
                  <div className="flex flex-wrap items-end gap-2">
                    <div className="min-w-[14rem] flex-1"><Field label={t("fin.col.resolveNote")}><input className={inputCls} value={notes[inv.id] ?? ""} onChange={(e) => setNotes({ ...notes, [inv.id]: e.target.value })} /></Field></div>
                    <Btn onClick={() => resolve(inv)} data-testid={`fin-resolve-${inv.id}`}>{t("fin.col.resolve")}</Btn>
                  </div>
                </div>
              )}
              {(st === "promise" || st === "broken") && (
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                  <p className="text-[12.5px] text-mute">{(inv.promises ?? []).filter((p) => p.status === "open").map((p) => t("fin.col.promiseLine", { date: p.date.slice(0, 10), amount: String(p.amount) })).join(" · ")}</p>
                  <Btn onClick={() => kept(inv)}>{t("fin.col.markKept")}</Btn>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={t("fin.col.invoice")}><input className={inputCls} value={dInv} onChange={(e) => setDInv(e.target.value)} data-testid="fin-dispute-invoice" /></Field>
        <Field label={t("fin.col.customer")}><input className={inputCls} value={dCus} onChange={(e) => setDCus(e.target.value)} /></Field>
        <Field label={t("fin.col.reason")}><input className={inputCls} value={dWhy} onChange={(e) => setDWhy(e.target.value)} data-testid="fin-dispute-reason" /></Field>
      </div>
      <div><Btn kind="primary" onClick={open} data-testid="fin-dispute-open">{t("fin.col.open")}</Btn></div>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={t("fin.col.invoice")}><input className={inputCls} value={pInv} onChange={(e) => setPInv(e.target.value)} /></Field>
        <Field label={t("fin.col.promiseDate")}><input className={inputCls} type="date" value={pDate} onChange={(e) => setPDate(e.target.value)} /></Field>
        <Field label={t("fin.col.promiseAmount")}><input className={inputCls} type="number" min={0} value={pAmt} onChange={(e) => setPAmt(e.target.value)} /></Field>
      </div>
      <div><Btn onClick={promise} data-testid="fin-promise-save">{t("fin.col.promise")}</Btn></div>
      <p className="text-[12px] text-mute">{t("fin.col.rules")}</p>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </Panel>
  );
}

// ---- clients ----

function Clients() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => finControlsApi.customers());
  const lists = useLoad(() => finControlsApi.lists());
  const { msg, setMsg, guard } = useGuard();
  const [name, setName] = useState("");
  const [country, setCountry] = useState("MX");
  const [taxId, setTaxId] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const customers = sortCustomers(data?.customers ?? []);
  const add = () => guard(async () => {
    const p = customerProblem(name, taxId, country);
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    await finControlsApi.register({ name: name.trim(), country: country.trim().toUpperCase(), tax_id: taxId.trim() });
    setName(""); setTaxId(""); setMsg({ kind: "ok", text: t("fin.cus.added") }); reload();
  });
  const rescreen = () => guard(async () => { const r = await finControlsApi.rescreen(); setMsg({ kind: "ok", text: t("fin.cus.rescreened", { n: r.screened }) }); reload(); });
  const real = (lists.data?.lists ?? []).filter((l) => !l.test);
  return (
    <Panel title={t("fin.cus.title")} body={t("fin.cus.body")} testid="fin-customers">
      {err && <Notice kind="err">{err}</Notice>}
      {lists.data && (real.length === 0
        ? <Notice kind="warn">{t("fin.cus.noLists")}</Notice>
        : <p className="text-[12px] text-mute">{t("fin.cus.lists", { names: real.map((l) => `${l.name} (${l.version})`).join(", ") })}</p>)}
      {data && customers.length === 0 && <p className="text-[12.5px] text-mute">{t("fin.cus.none")}</p>}
      <ul className="space-y-2">
        {customers.map((c) => {
          const sc = screeningLabel(c.screening);
          return (
            <li key={c.key} className="rounded-lg border border-line bg-panel2/40 p-3" data-testid={`fin-cus-${c.key}`}>
              <button type="button" className="flex w-full flex-wrap items-center justify-between gap-2 text-left" onClick={() => setOpen(open === c.key ? null : c.key)}>
                <span><b className="text-[13px] text-ink">{c.name}</b> <span className="text-[12px] text-mute">· {[c.country, c.tax_id].filter(Boolean).join(" ")}</span></span>
                <span className={`text-[12px] font-semibold ${c.readiness.ready ? "text-ok" : "text-warn"}`}>{t(c.readiness.ready ? "fin.cus.ready" : "fin.cus.notReady")}</span>
              </button>
              {open === c.key && <ClientDetail c={c} onChange={reload} />}
              {open !== c.key && <p className={`mt-1 text-[12px] ${toneCls[sc.tone]}`}>{t(sc.key)}</p>}
            </li>
          );
        })}
      </ul>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={t("fin.cus.name")}><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} data-testid="fin-cus-name" /></Field>
        <Field label={t("fin.cus.country")}><input className={inputCls} value={country} maxLength={2} onChange={(e) => setCountry(e.target.value)} /></Field>
        <Field label={t("fin.cus.taxId")}><input className={inputCls} value={taxId} onChange={(e) => setTaxId(e.target.value)} /></Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Btn kind="primary" onClick={add} data-testid="fin-cus-add">{t("fin.cus.add")}</Btn>
        <Btn onClick={rescreen}>{t("fin.cus.rescreen")}</Btn>
      </div>
      <p className="text-[12px] text-mute">{t("fin.cus.rules")}</p>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </Panel>
  );
}

function ClientDetail({ c, onChange }: { c: FinCustomer; onChange: () => void }) {
  const { t } = useT();
  const { msg, setMsg, guard } = useGuard();
  const [fd, setFd] = useState({ ...emptyFiscal(), name: c.name, rfc: c.tax_id ?? "" });
  const [answer, setAnswer] = useState<FiscalAnswer | null>(c.fiscal ?? null);
  const [credit, setCredit] = useState("");
  const [cur, setCur] = useState(c.credit?.currency ?? "MXN");
  const [note, setNote] = useState("");
  const sc = screeningLabel(c.screening);
  const done = (text: string) => { setMsg({ kind: "ok", text }); onChange(); };
  const checkFiscal = () => guard(async () => {
    const p = fiscalProblem(fd);
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    setAnswer(await finControlsApi.fiscal({ name: c.name, country: c.country ?? "MX", rfc: fd.rfc.trim(), regime: fd.regime.trim(), postal_code: fd.postal_code.trim(), cfdi_use: fd.cfdi_use.trim() }));
    done(t("fin.cus.fiscalChecked"));
  });
  const screen = () => guard(async () => { await finControlsApi.screen(c.name); done(t("fin.cus.screened")); });
  const decide = (decision: string) => guard(async () => {
    if (note.trim().length < 10) { setMsg({ kind: "err", text: t("fin.err.note") }); return; }
    await finControlsApi.resolveScreening(c.name, decision, note.trim()); setNote(""); done(t("fin.cus.decided"));
  });
  const approve = () => guard(async () => {
    const p = creditProblem(credit, cur);
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    await finControlsApi.credit(c.name, Number(credit), cur.trim().toUpperCase()); setCredit(""); done(t("fin.cus.creditApproved"));
  });
  return (
    <div className="mt-3 space-y-4" data-testid="fin-cus-detail">
      {c.readiness.missing && c.readiness.missing.length > 0 && (
        <div>
          <b className="text-[12px] text-ink">{t("fin.cus.missing")}</b>
          <ul className="mt-1 list-disc pl-5 text-[12.5px] text-warn">{c.readiness.missing.map((m) => <li key={m}>{t(missingKey(m))}</li>)}</ul>
        </div>
      )}
      <section className="space-y-2">
        <h3 className="text-[12.5px] font-semibold text-ink">{t("fin.cus.fiscal")}</h3>
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label={t("fin.cus.rfc")}><input className={inputCls} value={fd.rfc} onChange={(e) => setFd({ ...fd, rfc: e.target.value })} /></Field>
          <Field label={t("fin.cus.regime")}><input className={inputCls} value={fd.regime} maxLength={3} onChange={(e) => setFd({ ...fd, regime: e.target.value })} /></Field>
          <Field label={t("fin.cus.postal")}><input className={inputCls} value={fd.postal_code} maxLength={5} onChange={(e) => setFd({ ...fd, postal_code: e.target.value })} /></Field>
          <Field label={t("fin.cus.cfdiUse")}><input className={inputCls} value={fd.cfdi_use} maxLength={3} onChange={(e) => setFd({ ...fd, cfdi_use: e.target.value })} /></Field>
        </div>
        <div><Btn onClick={checkFiscal}>{t("fin.cus.fiscalCheck")}</Btn></div>
        {answer && (
          <div className="rounded-md border border-line bg-panel p-2 text-[12.5px]">
            <p className={answer.valid ? "text-ok" : "text-err"}>{t(answer.valid ? "fin.cus.fiscalOk" : "fin.cus.fiscalBad")}</p>
            {(answer.problem_codes ?? []).map((p) => <p key={p} className="text-err">{t(problemKey(p))}</p>)}
            {(answer.warning_codes ?? []).map((p) => <p key={p} className="text-warn">{t(warningKey(p))}</p>)}
            <p className="mt-1 text-[11.5px] text-mute">{t(disclaimerKey(answer.disclaimer_code))}</p>
          </div>
        )}
      </section>
      <section className="space-y-2">
        <h3 className="text-[12.5px] font-semibold text-ink">{t("fin.cus.screening")}</h3>
        <p className={`text-[12.5px] ${toneCls[sc.tone]}`}>{t(sc.key)}</p>
        <div className="flex flex-wrap gap-2">
          <Btn onClick={screen}>{t("fin.cus.screenNow")}</Btn>
        </div>
        {(needsCompliance(c.screening) || c.screening?.status === "blocked") && (
          <div className="space-y-2">
            <Field label={t("fin.cus.decisionNote")} hint={t("fin.cus.complianceOnly")}><input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
            <div className="flex flex-wrap gap-2">
              {c.screening?.status === "potential_match" && <Btn onClick={() => decide("cleared")}>{t("fin.cus.clearMatch")}</Btn>}
              {c.screening?.status === "potential_match" && <Btn kind="danger" onClick={() => decide("blocked")}>{t("fin.cus.blockMatch")}</Btn>}
              {c.screening?.status === "unverified" && <Btn onClick={() => decide("accepted_unverified")}>{t("fin.cus.acceptUnverified")}</Btn>}
            </div>
          </div>
        )}
      </section>
      <section className="space-y-2">
        <h3 className="text-[12.5px] font-semibold text-ink">{t("fin.cus.credit")}</h3>
        {c.credit && <p className="text-[12.5px] text-ok">{t("fin.cus.creditLine", { amount: String(c.credit.amount), currency: c.credit.currency, who: c.credit.approved_by })}</p>}
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label={t("fin.cus.creditAmount")}><input className={inputCls} type="number" min={0} value={credit} onChange={(e) => setCredit(e.target.value)} /></Field>
          <Field label={t("fin.cus.currency")}><input className={inputCls} value={cur} maxLength={3} onChange={(e) => setCur(e.target.value)} /></Field>
        </div>
        <div><Btn kind="primary" onClick={approve}>{t("fin.cus.creditApprove")}</Btn></div>
        <p className="text-[11.5px] text-mute">{t("fin.cus.creditRule")}</p>
      </section>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </div>
  );
}

// ---- hiring ----

function Hiring() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => finControlsApi.config());
  const { msg, setMsg, guard } = useGuard();
  const [countries, setCountries] = useState<string | null>(null);
  const cfg: FinConfig = data ?? { hiring: {} };
  const shown = countries ?? (cfg.hiring.posting_range_countries ?? []).join(", ");
  const save = (next: FinConfig) => guard(async () => { await finControlsApi.saveConfig(next); setMsg({ kind: "ok", text: t("adm.saved") }); setCountries(null); reload(); });
  const saveCountries = () => {
    const { codes, bad } = parseCountries(shown);
    if (bad.length > 0) { setMsg({ kind: "err", text: t("fin.hire.badCountry", { list: bad.join(", ") }) }); return; }
    save({ hiring: { ...cfg.hiring, posting_range_countries: codes } });
  };
  return (
    <Panel title={t("fin.hire.title")} body={t("fin.hire.body")} testid="fin-hiring">
      {err && <Notice kind="err">{err}</Notice>}
      <ul className="list-disc space-y-1 pl-5 text-[12.5px] text-ink2">
        <li>{t("fin.hire.ruleSalary")}</li>
        <li>{t("fin.hire.ruleLanguage")}</li>
      </ul>
      <label className="flex items-start gap-2 text-[12.5px] text-ink">
        <input type="checkbox" className="mt-0.5" checked={rangeBeforeInterview(cfg)} onChange={(e) => save({ hiring: { ...cfg.hiring, range_before_interview: e.target.checked } })} data-testid="fin-hire-range" />
        <span>{t("fin.hire.rangeBefore")}<span className="block text-[11.5px] text-mute">{t("fin.hire.rangeBeforeNote")}</span></span>
      </label>
      <Field label={t("fin.hire.countries")} hint={t("fin.hire.countriesNote")}><input className={inputCls} value={shown} onChange={(e) => setCountries(e.target.value)} data-testid="fin-hire-countries" /></Field>
      <div><Btn kind="primary" onClick={saveCountries}>{t("fin.hire.save")}</Btn></div>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </Panel>
  );
}
