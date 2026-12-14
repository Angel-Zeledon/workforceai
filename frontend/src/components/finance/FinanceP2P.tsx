"use client";
import { useRef, useState, type ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { financeP2PApi } from "@/lib/financeP2PApi";
import {
  chainReasonKey, doubtKey, exceptionNoteProblem, expenseDetailKey, expenseKey, issueKey, issueParams, matchSummaryKey, money, parseAmount, periodOk, posParams, reasonDetailKey, reasonKey,
  roleKey, sortFindings, sortIssues, sortReasons, statusKey, statusTone, stepBandKey, toleranceBody, whoProblem,
  type AuthorityChain, type AuthorityView, type ExpenseReview, type MatchOutcome, type Tone,
} from "@/lib/financeP2PLogic";
import { Btn } from "../ui";
import { Field, inputCls, Notice, Panel, thCls, tdCls, useErrText, useLoad } from "../admin/AdminParts";

type Msg = { kind: "ok" | "err" | "warn"; text: string } | null;
const toneCls: Record<Tone, string> = { ok: "text-ok", warn: "text-warn", err: "text-err" };

type T = (key: string, vars?: Record<string, string | number>) => string;

/** The chain of approvers written from the codes the server sent: who, and the band of the matrix that decided it. */
function ChainView({ chain, t }: { chain: AuthorityChain; t: T }) {
  const reason = chainReasonKey(chain);
  return (
    <div className="space-y-2">
      <ol className="list-decimal space-y-1 pl-5 text-[13px] text-ink">
        {chain.steps.map((st, i) => (
          <li key={i}>
            <b>{st.sheet || t(roleKey(st.approver.kind))}</b>
            {chain.steps.length > 1 ? <span className="ml-1 text-mute">({t("fp.who.level", { n: st.level })})</span> : null}
          </li>
        ))}
      </ol>
      <ul className="space-y-0.5 text-[12.5px] text-ink2">
        {reason ? <li>{t(reason, { ...(chain.reason_args ?? {}) })}</li> : (
          <>
            <li>{t("fp.who.amount.line", { amount: money(chain.amount), currency: chain.currency })}</li>
            {(chain.prior ?? 0) > 0 && (
              <li>{t("fp.who.prior", { total: money(chain.amount + (chain.prior ?? 0)), currency: chain.currency, amount: money(chain.amount), prior: money(chain.prior ?? 0), days: chain.window_days ?? 0 })}</li>
            )}
            {chain.steps.map((st, i) => (
              <li key={i}>{t(stepBandKey(st), {
                min: money(st.min), max: money(st.max), currency: st.currency ?? chain.currency, scope: st.dept ? t("fp.who.scope", { dept: st.dept }) : "",
                who: st.sheet || t(roleKey(st.approver.kind)), row: st.row ?? 0,
              })}</li>
            ))}
            {chain.steps.length > 1 && <li>{t("fp.who.count", { n: chain.steps.length })}</li>}
          </>
        )}
      </ul>
    </div>
  );
}

function useGuard() {
  const errText = useErrText();
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);
  const guard = async (fn: () => Promise<void>) => { setMsg(null); setBusy(true); try { await fn(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); } finally { setBusy(false); } };
  return { msg, setMsg, guard, busy };
}

const Msgs = ({ msg }: { msg: Msg }) => (msg ? <Notice kind={msg.kind}>{msg.text}</Notice> : null);
const row = "grid gap-3 sm:grid-cols-2 lg:grid-cols-4";

function FilePick({ label, hint, accept, multiple, onFiles, testid }: { label: string; hint?: string; accept: string; multiple?: boolean; onFiles: (f: File[]) => void; testid: string }) {
  return (
    <Field label={label} hint={hint}>
      <input type="file" data-testid={testid} accept={accept} multiple={multiple} onChange={(e) => onFiles(Array.from(e.target.files ?? []))} className="block w-full text-[12.5px] text-ink2 file:mr-3 file:rounded-md file:border file:border-line-strong file:bg-panel file:px-3 file:py-1.5 file:text-[12.5px] file:font-semibold" />
    </Field>
  );
}

/* ------------------------------------------------------------------ authority matrix ------------------------------------------------------------------ */

/** The matrix of authority: the sheet the company already keeps, previewed with its problems before it is saved, and «¿Quién aprobaría esto?». */
export function AuthorityPanel({ department = "" }: { department?: string }) {
  const { t } = useT();
  const { data, reload } = useLoad(() => financeP2PApi.authority());
  const { msg, setMsg, guard, busy } = useGuard();
  const [file, setFile] = useState<File | null>(null);
  const [view, setView] = useState<AuthorityView | null>(null);
  const input = useRef<HTMLDivElement>(null);

  const preview = () => guard(async () => {
    if (!file) { setMsg({ kind: "err", text: t("fp.auth.err.file") }); return; }
    setView(await financeP2PApi.preview(file));
  });
  const save = () => guard(async () => {
    if (!file) return;
    const v = await financeP2PApi.importSheet(file);
    setView(v);
    if (v.can_import) { setMsg({ kind: "ok", text: t("fp.auth.saved", { n: v.rows.length }) }); reload(); } else setMsg({ kind: "err", text: t("fp.auth.notsaved") });
  });

  const shown = view ?? data;
  return (
    <div className="space-y-5" data-testid="fp-authority">
      <Panel title={t("fp.auth.title")} help="authorityMatrix" body={t("fp.auth.body")}>
        <div ref={input} className="grid gap-3">
          <FilePick testid="fp-auth-file" label={t("fp.auth.file")} hint={t("fp.auth.file.hint")} accept=".xlsx,.csv,.txt" onFiles={(f) => { setFile(f[0] ?? null); setView(null); }} />
          <div className="flex flex-wrap gap-2">
            <Btn data-testid="fp-auth-preview" onClick={preview} disabled={busy || !file}>{t("fp.auth.preview")}</Btn>
            <Btn data-testid="fp-auth-save" kind="primary" onClick={save} disabled={busy || !file || (view !== null && !view.can_import)}>{t("fp.auth.save")}</Btn>
          </div>
          <Msgs msg={msg} />
        </div>
        {view && <Issues view={view} />}
        {shown && shown.rows.length > 0 && <Rows view={shown} current={view === null} />}
        {shown && shown.rows.length === 0 && !view && <p className="text-[12.5px] text-mute" data-testid="fp-auth-empty">{t("fp.auth.empty")}</p>}
      </Panel>
      <Who department={department} />
    </div>
  );
}

function Issues({ view }: { view: AuthorityView }) {
  const { t } = useT();
  const list = sortIssues(view.issues);
  return (
    <div className="space-y-2" data-testid="fp-auth-issues">
      <p className={`text-[13px] font-semibold ${view.errors ? "text-err" : "text-ok"}`}>
        {view.errors ? t("fp.auth.errors", { n: view.errors }) : t("fp.auth.clean")}{view.warnings ? ` · ${t("fp.auth.warnings", { n: view.warnings })}` : ""}
      </p>
      <ul className="space-y-1">
        {list.map((i, k) => {
          const key = issueKey(i.code);
          return (
            <li key={k} data-testid={`fp-issue-${i.code}`} className={`rounded-md border px-3 py-1.5 text-[12.5px] ${i.severity === "error" ? "border-err/30 bg-err/5 text-err" : "border-warn/30 bg-warn/5 text-warn"}`}>
              {i.row ? <b className="mr-1">{t("fp.auth.row", { n: i.row })}</b> : null}{key ? t(key, issueParams(i.args, (kind, dept, currency) => t("fp.ctx", { kind: kind || t("fp.ctx.allKinds"), dept: dept || t("fp.ctx.allDepts"), currency })))
                : t("fp.issue.unknown")}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Rows({ view, current }: { view: AuthorityView; current: boolean }) {
  const { t } = useT();
  return (
    <div className="space-y-1">
      <p className="text-[12px] font-semibold text-mute">{current ? t("fp.auth.inforce", { n: view.rows.length, days: view.window_days }) : t("fp.auth.read", { n: view.rows.length })}</p>
      <div className="max-h-[320px] overflow-auto rounded-md border border-line">
        <table className="w-full min-w-[560px]">
          <thead><tr><th className={thCls}>{t("fp.col.type")}</th><th className={thCls}>{t("fp.col.dept")}</th><th className={thCls}>{t("fp.col.band")}</th><th className={thCls}>{t("fp.col.approver")}</th><th className={thCls}>{t("fp.col.level")}</th></tr></thead>
          <tbody>
            {view.rows.map((r, i) => (
              <tr key={i} className="border-t border-line">
                <td className={tdCls}>{r.commit_text || r.commitment}</td>
                <td className={tdCls}>{r.dept_text || t("fp.col.all")}</td>
                <td className={tdCls}>{money(r.min)} – {r.unlimited ? t("fp.col.nolimit") : money(r.max)} {r.currency}</td>
                <td className={tdCls}>{r.label || "—"}</td>
                <td className={tdCls}>{r.level}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** «¿Quién aprobaría esto?»: type, amount, department → the chain, in sentences. */
function Who({ department }: { department: string }) {
  const { t } = useT();
  const { msg, setMsg, guard, busy } = useGuard();
  const [type, setType] = useState("compra");
  const [amount, setAmount] = useState("");
  const [cur, setCur] = useState("");
  const [dept, setDept] = useState(department);
  const [supplier, setSupplier] = useState("");
  const [chain, setChain] = useState<AuthorityChain | null>(null);
  const ask = () => guard(async () => {
    const p = whoProblem(type, amount);
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    setChain(await financeP2PApi.who({ type: type.trim(), amount: parseAmount(amount) ?? 0, currency: cur.trim(), department: dept.trim(), supplier: supplier.trim() }));
  });
  return (
    <Panel title={t("fp.who.title")} help="sod" body={t("fp.who.body")} testid="fp-who">
      <div className={row}>
        <Field label={t("fp.who.type")}>
          <select data-testid="fp-who-type" value={type} onChange={(e) => setType(e.target.value)} className={inputCls}>
            {["compra", "pago", "contrato", "gasto", "contratación"].map((k) => <option key={k} value={k}>{t(`fp.kind.${k}`)}</option>)}
          </select>
        </Field>
        <Field label={t("fp.who.amount")}><input data-testid="fp-who-amount" value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" className={inputCls} /></Field>
        <Field label={t("fp.who.currency")} hint={t("fp.who.currency.hint")}><input data-testid="fp-who-cur" value={cur} onChange={(e) => setCur(e.target.value.toUpperCase())} maxLength={3} className={inputCls} /></Field>
        <Field label={t("fp.who.dept")}><input data-testid="fp-who-dept" value={dept} onChange={(e) => setDept(e.target.value)} className={inputCls} /></Field>
        <Field label={t("fp.who.supplier")} hint={t("fp.who.supplier.hint")}><input data-testid="fp-who-supplier" value={supplier} onChange={(e) => setSupplier(e.target.value)} className={inputCls} /></Field>
      </div>
      <Btn data-testid="fp-who-ask" kind="primary" onClick={ask} disabled={busy}>{t("fp.who.ask")}</Btn>
      <Msgs msg={msg} />
      {chain && (
        <div className="space-y-2" data-testid="fp-who-answer">
          {chain.fallback && <Notice kind="warn">{t("fp.who.fallback")}</Notice>}
          <ChainView chain={chain} t={t} />
        </div>
      )}
    </Panel>
  );
}

/* ------------------------------------------------------------------ three-way match ------------------------------------------------------------------ */

/** Tolerances of the company, the match of an invoice against its order and receipts, and the release of an exception. */
export function ThreeWayPanel({ department = "" }: { department?: string }) {
  return (
    <div className="space-y-5" data-testid="fp-p2p">
      <Match department={department} />
      <TolerancesEditor />
    </div>
  );
}

function Match({ department }: { department: string }) {
  const { t } = useT();
  const { msg, setMsg, guard, busy } = useGuard();
  const [po, setPo] = useState<File | null>(null);
  const [receipts, setReceipts] = useState<File[]>([]);
  const [invoice, setInvoice] = useState<File | null>(null);
  const [register, setRegister] = useState(true);
  const [out, setOut] = useState<MatchOutcome | null>(null);
  const [note, setNote] = useState("");
  const form = () => (po && invoice ? { po, receipts, invoice, department, register } : null);
  const run = () => guard(async () => {
    const f = form();
    if (!f) { setMsg({ kind: "err", text: t("fp.tw.err.files") }); return; }
    setOut(null);
    setOut(await financeP2PApi.threeWay(f));
  });
  const release = () => guard(async () => {
    const f = form();
    const p = exceptionNoteProblem(note);
    if (!f) return;
    if (p) { setMsg({ kind: "err", text: t(p) }); return; }
    const r = await financeP2PApi.threeWay(f, note);
    setOut(r); setNote("");
    setMsg({ kind: "ok", text: t("fp.exc.released") });
  });
  const res = out?.result;
  return (
    <Panel title={t("fp.tw.title")} help="threeWayMatch" body={t("fp.tw.body")} testid="fp-match">
      <div className={row}>
        <FilePick testid="fp-tw-po" label={t("fp.tw.po")} hint={t("fp.tw.po.hint")} accept=".xlsx,.csv,.txt" onFiles={(f) => setPo(f[0] ?? null)} />
        <FilePick testid="fp-tw-receipt" label={t("fp.tw.receipt")} hint={t("fp.tw.receipt.hint")} accept=".xlsx,.csv,.txt" multiple onFiles={setReceipts} />
        <FilePick testid="fp-tw-invoice" label={t("fp.tw.invoice")} hint={t("fp.tw.invoice.hint")} accept=".xml,.xlsx,.csv,.txt" onFiles={(f) => setInvoice(f[0] ?? null)} />
      </div>
      <label className="flex items-center gap-2 text-[12.5px] text-ink2"><input type="checkbox" checked={register} onChange={(e) => setRegister(e.target.checked)} />{t("fp.tw.register")}</label>
      <Btn data-testid="fp-tw-run" kind="primary" onClick={run} disabled={busy}>{t("fp.tw.run")}</Btn>
      <Msgs msg={msg} />
      {res && (
        <div className="space-y-3" data-testid="fp-tw-result">
          <p className={`text-[14px] font-semibold ${toneCls[statusTone(res.status)]}`} data-testid="fp-tw-status">{t(statusKey(res.status))}{out?.registered ? ` · ${t("fp.tw.registered")}` : ""}</p>
          <p className="text-[12.5px] text-ink2">
            {res.status === "blocked" && res.reasons.some((r) => r.status === "blocked" && reasonDetailKey(r.code))
              ? t("fp.match.sum.blocked.why", { why: (() => { const r = sortReasons(res.reasons).find((x) => x.status === "blocked" && reasonDetailKey(x.code)); return r ? t(reasonDetailKey(r.code), posParams(r.args)) : ""; })() })
              : t(matchSummaryKey(res.status))}
          </p>
          {res.reasons.length > 0 && (
            <ul className="space-y-1">
              {sortReasons(res.reasons).map((r, i) => {
                const k = reasonKey(r.code);
                return (
                  <li key={i} data-testid={`fp-reason-${r.code}`} className={`rounded-md border px-3 py-1.5 text-[12.5px] ${r.status === "blocked" ? "border-err/30 bg-err/5" : "border-warn/30 bg-warn/5"}`}>
                    {k ? <b className="mr-1">{t(k)}</b> : null}<span className="text-ink2">{reasonDetailKey(r.code) ? t(reasonDetailKey(r.code), posParams(r.args)) : null}</span>
                  </li>
                );
              })}
            </ul>
          )}
          {res.status === "blocked" && (
            <div className="space-y-2 rounded-md border border-line p-3" data-testid="fp-exception">
              <p className="text-[13px] font-semibold text-ink">{t("fp.exc.title", { amount: money(res.exception_amount, res.currency) })}</p>
              {out?.approver && (
                <div className="text-[12.5px] text-ink2" data-testid="fp-exc-chain">
                  <p className="font-medium">{t("fp.exc.who")}</p>
                  <ChainView chain={out.approver} t={t} />
                </div>
              )}
              <Field label={t("fp.exc.note")} hint={t("fp.exc.note.hint")}><textarea data-testid="fp-exc-note" value={note} onChange={(e) => setNote(e.target.value)} rows={2} className={inputCls} /></Field>
              <Btn data-testid="fp-exc-release" onClick={release} disabled={busy}>{t("fp.exc.release")}</Btn>
              <p className="text-[11.5px] text-mute">{t("fp.exc.sod")}</p>
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}

function TolerancesEditor() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => financeP2PApi.tolerances());
  const { msg, setMsg, guard, busy } = useGuard();
  const [f, setF] = useState<{ pricePct: string; priceAbs: string; either: boolean; qtyPct: string; taxAbs: string; fxPct: string } | null>(null);
  const cur = f ?? (data ? {
    pricePct: String(data.default.price.percent ?? 0), priceAbs: String(data.default.price.absolute ?? 0), either: !!data.default.price.either,
    qtyPct: String(data.default.qty.percent ?? 0), taxAbs: String(data.default.tax.absolute ?? 0), fxPct: String(data.fx_percent ?? 1),
  } : null);
  const set = (k: keyof NonNullable<typeof f>, v: string | boolean) => cur && setF({ ...cur, [k]: v });
  const save = () => guard(async () => {
    const body = cur && toleranceBody(cur);
    if (!body) { setMsg({ kind: "err", text: t("fp.tol.err") }); return; }
    await financeP2PApi.saveTolerances(body);
    setF(null); setMsg({ kind: "ok", text: t("fp.tol.saved") }); reload();
  });
  return (
    <Panel title={t("fp.tol.title")} body={t("fp.tol.body")} testid="fp-tol">
      {err && <Notice kind="err">{err}</Notice>}
      {cur && (
        <>
          <div className={row}>
            <Field label={t("fp.tol.price.pct")}><input data-testid="fp-tol-pricepct" value={cur.pricePct} onChange={(e) => set("pricePct", e.target.value)} inputMode="decimal" className={inputCls} /></Field>
            <Field label={t("fp.tol.price.abs")}><input data-testid="fp-tol-priceabs" value={cur.priceAbs} onChange={(e) => set("priceAbs", e.target.value)} inputMode="decimal" className={inputCls} /></Field>
            <Field label={t("fp.tol.qty.pct")} hint={t("fp.tol.qty.hint")}><input data-testid="fp-tol-qtypct" value={cur.qtyPct} onChange={(e) => set("qtyPct", e.target.value)} inputMode="decimal" className={inputCls} /></Field>
            <Field label={t("fp.tol.tax.abs")} hint={t("fp.tol.tax.hint")}><input data-testid="fp-tol-taxabs" value={cur.taxAbs} onChange={(e) => set("taxAbs", e.target.value)} inputMode="decimal" className={inputCls} /></Field>
            <Field label={t("fp.tol.fx")} hint={t("fp.tol.fx.hint")}><input data-testid="fp-tol-fx" value={cur.fxPct} onChange={(e) => set("fxPct", e.target.value)} inputMode="decimal" className={inputCls} /></Field>
          </div>
          <label className="flex items-center gap-2 text-[12.5px] text-ink2"><input type="checkbox" data-testid="fp-tol-either" checked={cur.either} onChange={(e) => set("either", e.target.checked)} />{t("fp.tol.either")}</label>
          <Btn data-testid="fp-tol-save" kind="primary" onClick={save} disabled={busy}>{t("fp.tol.save")}</Btn>
        </>
      )}
      <Msgs msg={msg} />
    </Panel>
  );
}

/* ------------------------------------------------------------------ expenses ------------------------------------------------------------------ */

/** Expense report (sheet and/or photos of receipts) checked against the policy of the country; what breaks it goes to the independent auditor. */
export function ExpensesPanel() {
  const { t } = useT();
  const { msg, setMsg, guard, busy } = useGuard();
  const [file, setFile] = useState<File | undefined>();
  const [photos, setPhotos] = useState<File[]>([]);
  const [country, setCountry] = useState("MX");
  const [rates, setRates] = useState("");
  const [person, setPerson] = useState("");
  const [out, setOut] = useState<ExpenseReview | null>(null);
  const run = () => guard(async () => {
    if (!file && photos.length === 0) { setMsg({ kind: "err", text: t("fp.exp.err.files") }); return; }
    setOut(null);
    setOut(await financeP2PApi.expenses({ file, photos, country, rates, person }));
  });
  return (
    <Panel title={t("fp.exp.title")} body={t("fp.exp.body")} testid="fp-expenses">
      <div className={row}>
        <FilePick testid="fp-exp-file" label={t("fp.exp.file")} hint={t("fp.exp.file.hint")} accept=".xlsx,.csv,.txt" onFiles={(f) => setFile(f[0])} />
        <FilePick testid="fp-exp-photos" label={t("fp.exp.photos")} hint={t("fp.exp.photos.hint")} accept="image/*" multiple onFiles={setPhotos} />
        <Field label={t("fp.exp.country")}>
          <select data-testid="fp-exp-country" value={country} onChange={(e) => setCountry(e.target.value)} className={inputCls}>
            {["MX", "ES", "CO", "CL", "PE", "AR", "BR", "US"].map((c) => <option key={c} value={c}>{t(`fp.country.${c}`)}</option>)}
          </select>
        </Field>
        <Field label={t("fp.exp.person")} hint={t("fp.exp.person.hint")}><input data-testid="fp-exp-person" value={person} onChange={(e) => setPerson(e.target.value)} className={inputCls} /></Field>
        <Field label={t("fp.exp.rates")} hint={t("fp.exp.rates.hint")}><input data-testid="fp-exp-rates" value={rates} onChange={(e) => setRates(e.target.value)} placeholder="USD:18.5, EUR:20" className={inputCls} /></Field>
      </div>
      <Btn data-testid="fp-exp-run" kind="primary" onClick={run} disabled={busy}>{t("fp.exp.run")}</Btn>
      <Msgs msg={msg} />
      {out && (
        <div className="space-y-2" data-testid="fp-exp-result">
          <p className={`text-[13px] font-semibold ${out.blocking ? "text-err" : out.review ? "text-warn" : "text-ok"}`}>
            {out.blocking === 0 && out.review === 0 ? t("fp.exp.clean", { n: out.result.lines }) : t("fp.exp.summary", { lines: out.result.lines, block: out.blocking, review: out.review })}
          </p>
          {out.blocking > 0 && <p className="text-[12px] text-mute">{t("fp.exp.auditor")}</p>}
          <ul className="space-y-1">
            {sortFindings(out.result.findings).map((x, i) => {
              const k = expenseKey(x.kind);
              return (
                <li key={i} data-testid={`fp-exp-${x.kind}`} className={`rounded-md border px-3 py-1.5 text-[12.5px] ${x.severity === "block" ? "border-err/30 bg-err/5" : "border-warn/30 bg-warn/5"}`}>
                  <b className="mr-1">{t("fp.auth.row", { n: x.row })}{x.person ? ` · ${x.person}` : ""}</b>{k ? <b className="mr-1">{t(k)}.</b> : null}
                  <span className="text-ink2">
                    {x.kind === "photo_doubt" ? `${x.args?.file ?? ""}: ${doubtKey(x.args?.doubt ?? "") ? t(doubtKey(x.args?.doubt ?? "")) : ""}` : expenseDetailKey(x.kind) ? t(expenseDetailKey(x.kind), posParams(x.args)) : null}
                  </span>{x.advisor ? <i className="ml-1 text-mute">({t("fp.exp.advisor")})</i> : null}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </Panel>
  );
}

/* ------------------------------------------------------------------ auditor pack ------------------------------------------------------------------ */

/** The pack of a period for the external auditor: who prepared, who approved, evidence, exceptions and reopenings, signed. */
export function AuditorPackPanel(): ReactNode {
  const { t } = useT();
  const { msg, setMsg, guard, busy } = useGuard();
  const [period, setPeriod] = useState(() => new Date().toISOString().slice(0, 7));
  const get = () => guard(async () => {
    if (!periodOk(period)) { setMsg({ kind: "err", text: t("fp.pack.err") }); return; }
    await financeP2PApi.pack(period);
    setMsg({ kind: "ok", text: t("fp.pack.done") });
  });
  return (
    <Panel title={t("fp.pack.title")} body={t("fp.pack.body")} testid="fp-pack">
      <div className="max-w-xs"><Field label={t("fp.pack.period")} hint={t("fp.pack.period.hint")}><input data-testid="fp-pack-period" value={period} onChange={(e) => setPeriod(e.target.value)} className={inputCls} /></Field></div>
      <Btn data-testid="fp-pack-get" kind="primary" onClick={get} disabled={busy}>{t("fp.pack.get")}</Btn>
      <Msgs msg={msg} />
      <p className="text-[11.5px] text-mute">{t("fp.pack.signed")}</p>
    </Panel>
  );
}
