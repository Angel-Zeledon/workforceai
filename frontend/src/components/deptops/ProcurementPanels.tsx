"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { deptopsApi, type Comparison, type OrderResult, type Reason } from "@/lib/deptopsApi";
import { docTone, fromCents, money, sortReasons, toCents, usageTone, weightsOk } from "@/lib/deptopsLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad } from "../bizwork/shared";
import { DopsError, sel } from "./shared";
import { useAssistForm } from "@/lib/uiActions/useAssistForm";

const today = () => new Date().toISOString().slice(0, 10);
const DOC_TYPES = ["tax_certificate", "insurance", "repse", "contract", "bank_certificate", "other"];

/** «Proveedores»: the supplier file with the validity of each document, a tax-id check («sin verificar» until a person
 *  looks it up) and a block that stops any order to a supplier whose papers are missing or expired. */
export function SuppliersPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => deptopsApi.suppliers(officeId), [officeId]);
  const org = useLoad(() => deptopsApi.orgSuppliers(), []);
  const [of, setOf] = useState({ name: "", country: "MX", tax_id: "" });
  const act = useAction();
  const [f, setF] = useState({ name: "", country: "MX", tax_id: "", services: false, need_insurance: false, need_contract: false });
  const [doc, setDoc] = useState({ supplier: "", type: "tax_certificate", number: "", expires: "", ref: "" });
  const run = (fn: () => Promise<unknown>) => act.run(async () => { await fn(); reload(); org.reload(); });
  // voice / typed control: adding the supplier is a confirmed action
  const hi = useAssistForm("supplier-file", {
    values: { name: f.name, country: f.country, tax_id: f.tax_id, services: f.services, need_insurance: f.need_insurance, need_contract: f.need_contract },
    set: {
      name: (v) => setF((x) => ({ ...x, name: v })), country: (v) => setF((x) => ({ ...x, country: v.slice(0, 2).toUpperCase() })), tax_id: (v) => setF((x) => ({ ...x, tax_id: v })),
      services: (v) => setF((x) => ({ ...x, services: v === "true" })), need_insurance: (v) => setF((x) => ({ ...x, need_insurance: v === "true" })), need_contract: (v) => setF((x) => ({ ...x, need_contract: v === "true" })),
    },
    actions: { add: async () => { if (f.name.trim() && f.tax_id.trim() && !act.busy) await run(async () => { await deptopsApi.saveSupplier({ office_id: officeId, ...f }); setF({ ...f, name: "", tax_id: "" }); }); } },
  });
  const linked = new Set((data?.suppliers ?? []).map((x) => x.org_supplier_id).filter(Boolean));
  return (
    <div className="grid gap-5" data-testid="dops-suppliers">
      <section>
        <PanelHead title={t("dops.sup.title")} hint={t("dops.sup.hint")} />
        <Card className="grid gap-2.5" testid="dops-sup-form">
          <div className="grid gap-2.5 sm:grid-cols-3">
            <Field label={t("dops.sup.name")}><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className={`${inputCls} ${hi("name")}`} /></Field>
            <Field label={t("dops.sup.country")}><input value={f.country} maxLength={2} onChange={(e) => setF({ ...f, country: e.target.value.toUpperCase() })} className={`${inputCls} ${hi("country")}`} /></Field>
            <Field label={t("dops.sup.taxId")}><input value={f.tax_id} onChange={(e) => setF({ ...f, tax_id: e.target.value })} className={`${inputCls} ${hi("tax_id")}`} /></Field>
          </div>
          <div className="flex flex-wrap gap-4 text-[12.5px] text-ink2">
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={f.services} onChange={(e) => setF({ ...f, services: e.target.checked })} />{t("dops.sup.services")}</label>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={f.need_insurance} onChange={(e) => setF({ ...f, need_insurance: e.target.checked })} />{t("dops.sup.needInsurance")}</label>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={f.need_contract} onChange={(e) => setF({ ...f, need_contract: e.target.checked })} />{t("dops.sup.needContract")}</label>
          </div>
          <div><button type="button" className={btnPrimary} disabled={!f.name.trim() || !f.tax_id.trim() || act.busy} data-testid="dops-sup-save" onClick={() => run(async () => { await deptopsApi.saveSupplier({ office_id: officeId, ...f }); setF({ ...f, name: "", tax_id: "" }); })}>{t("dops.sup.add")}</button></div>
          <DopsError err={act.err} />
        </Card>
      </section>
      <section>
        <PanelHead title={t("dops.org.title")} hint={t("dops.org.hint")} />
        {org.data?.suppliers.length === 0 && <Empty>{t("dops.org.empty")}</Empty>}
        <ul className="grid gap-1.5">
          {org.data?.suppliers.map((o) => (
            <li key={o.id} className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-line px-3 py-2 text-[13px]" data-testid="dops-org-row">
              <span>{o.name} <span className="text-mute">· {o.country} · {o.tax_id}</span></span>
              <span className="flex items-center gap-1.5">
                <Pill tone={o.blocked ? "bad" : o.usable ? "ok" : "warn"}>{o.blocked ? t("dops.sup.blocked") : o.usable ? t("dops.sup.usable") : t("dops.sup.notUsable")}</Pill>
                {linked.has(o.id) ? <Pill tone="info">{t("dops.org.linked")}</Pill> : <button type="button" className={btnGhost} disabled={act.busy} onClick={() => run(() => deptopsApi.linkSupplier(officeId, o.id))}>{t("dops.org.use")}</button>}
              </span>
            </li>))}
        </ul>
        <details className="mt-2"><summary className="cursor-pointer text-[12.5px] text-accent">{t("dops.org.keep")}</summary>
          <Card className="mt-2 flex flex-wrap items-end gap-2.5" testid="dops-org-form">
            <Field label={t("dops.sup.name")}><input value={of.name} onChange={(e) => setOf({ ...of, name: e.target.value })} className={inputCls} /></Field>
            <Field label={t("dops.sup.country")}><input value={of.country} maxLength={2} onChange={(e) => setOf({ ...of, country: e.target.value.toUpperCase() })} className={`${inputCls} w-20`} /></Field>
            <Field label={t("dops.sup.taxId")}><input value={of.tax_id} onChange={(e) => setOf({ ...of, tax_id: e.target.value })} className={inputCls} /></Field>
            <button type="button" className={btnPrimary} disabled={!of.name.trim() || !of.tax_id.trim() || act.busy} onClick={() => run(async () => { await deptopsApi.saveSupplier({ office_id: "", ...of }); setOf({ ...of, name: "", tax_id: "" }); })}>{t("dops.org.add")}</button>
          </Card>
          <p className="mt-1 text-[11.5px] text-mute">{t("dops.org.keepHint")}</p>
        </details>
      </section>
      <DopsError err={err ?? org.err} onRetry={reload} />
      {!data && !err && <Loading rows={3} />}
      {data && data.suppliers.length === 0 && <Empty>{t("dops.sup.empty")}</Empty>}
      {data?.suppliers.map((s) => (
        <Card key={s.id} testid="dops-sup-row" className="grid gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0"><h3 className="text-[14px] font-semibold text-ink">{s.name}</h3><p className="text-[12px] text-mute">{s.country} · {s.tax_id}</p></div>
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill tone={s.tax_id_check?.valid === false ? "bad" : s.tax_id_check?.status === "verified" ? "ok" : "mute"}>{t(`dops.sup.tax.${s.tax_id_check?.valid === false ? "invalid" : s.tax_id_check?.status ?? "sin_verificar"}`)}</Pill>
              <Pill tone={s.blocked ? "bad" : s.usable ? "ok" : "warn"}>{s.blocked ? t("dops.sup.blocked") : s.usable ? t("dops.sup.usable") : t("dops.sup.notUsable")}</Pill>
              <button type="button" className={btnGhost} disabled={act.busy} onClick={() => { const reason = s.blocked ? "" : window.prompt(t("dops.sup.blockReason")) ?? ""; if (!s.blocked && !reason.trim()) return; void run(() => deptopsApi.blockSupplier(s.id, !s.blocked, reason)); }}>{s.blocked ? t("dops.sup.unblock") : t("dops.sup.block")}</button>
            </div>
          </div>
          {(s.missing?.length || s.expired?.length || s.expiring?.length) ? (
            <ul className="flex flex-wrap gap-1.5">
              {[...(s.missing ?? []).map((c) => ["missing", c] as const), ...(s.expired ?? []).map((c) => ["expired", c] as const), ...(s.expiring ?? []).map((c) => ["expiring", c] as const)].map(([k, c]) => (
                <li key={`${k}:${c}`}><Pill tone={k === "expiring" ? "warn" : "bad"}>{t(`dops.sup.issue.${k}`, { doc: t(`dops.doc.${c}`) })}</Pill></li>
              ))}
            </ul>
          ) : null}
          <ul className="grid gap-1 text-[12.5px]">
            {s.docs.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2">
                <span>{t(`dops.doc.${d.type}`)}{d.number ? ` · ${d.number}` : ""}{d.expires ? ` · ${d.expires}` : ""}{d.inherited ? ` · ${t("dops.org.inherited")}` : ""}</span>
                <span className="flex items-center gap-1.5"><Pill tone={docTone(d.status)}>{t(`dops.doc.s.${d.status ?? "valid"}`)}</Pill>{!d.inherited && <button type="button" className="text-[12px] text-mute underline" onClick={() => run(() => deptopsApi.removeDoc(s.id, d.id))}>{t("dops.remove")}</button>}</span>
              </li>
            ))}
          </ul>
          {doc.supplier === s.id ? (
            <div className="flex flex-wrap items-end gap-2">
              <select value={doc.type} onChange={(e) => setDoc({ ...doc, type: e.target.value })} className={sel} aria-label={t("dops.sup.docType")}>{DOC_TYPES.map((x) => <option key={x} value={x}>{t(`dops.doc.${x}`)}</option>)}</select>
              <input placeholder={t("dops.sup.docNumber")} value={doc.number} onChange={(e) => setDoc({ ...doc, number: e.target.value })} className={`${inputCls} w-36`} />
              <input type="date" aria-label={t("dops.sup.docExpires")} value={doc.expires} onChange={(e) => setDoc({ ...doc, expires: e.target.value })} className={inputCls} />
              <input placeholder={t("dops.sup.docRef")} value={doc.ref} onChange={(e) => setDoc({ ...doc, ref: e.target.value })} className={`${inputCls} w-44`} />
              <button type="button" className={btnPrimary} disabled={act.busy} onClick={() => run(async () => { await deptopsApi.addDoc(s.id, { type: doc.type, number: doc.number, expires: doc.expires, ref: doc.ref }); setDoc({ ...doc, supplier: "", number: "", expires: "", ref: "" }); })}>{t("dops.save")}</button>
            </div>
          ) : <div><button type="button" className={btnGhost} onClick={() => setDoc({ ...doc, supplier: s.id })}>{t("dops.sup.addDoc")}</button></div>}
        </Card>
      ))}
    </div>
  );
}

function ReasonList({ reasons }: { reasons: Reason[] }) {
  const { t } = useT();
  return (
    <ul className="grid gap-1" data-testid="dops-reasons">
      {sortReasons(reasons).map((r, i) => { const p = { ...(r.params ?? {}) }; if (p.type) p.type = t(`dops.doc.${p.type}`); return <li key={`${r.code}${i}`}><Pill tone={r.severity === "block" ? "bad" : "warn"}>{t(`dops.reason.${r.code}`, p)}</Pill></li>; })}
    </ul>
  );
}

/** «Contratos marco y pedidos»: a ceiling per contract; every order is checked against the ceiling, the validity and
 *  the supplier's papers before it is committed, so splitting an order does not get around it. */
export function ContractsPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const fw = useLoad(() => deptopsApi.frameworks(officeId), [officeId]);
  const od = useLoad(() => deptopsApi.orders(officeId), [officeId]);
  const sp = useLoad(() => deptopsApi.suppliers(officeId), [officeId]);
  const act = useAction();
  const [f, setF] = useState({ supplier_id: "", name: "", ceiling: "", currency: "MXN", from: today(), to: "", categories: "" });
  const [o, setO] = useState({ supplier_id: "", category: "", amount: "", currency: "MXN", framework_id: "", ref: "" });
  const [res, setRes] = useState<OrderResult | null>(null);
  const reloadAll = () => { fw.reload(); od.reload(); sp.reload(); };
  const order = (accept: boolean) => ({ office_id: officeId, dept_id: officeId, supplier_id: o.supplier_id, category: o.category, amount: toCents(Number(o.amount)), currency: o.currency, date: today(), framework_id: o.framework_id || undefined, ref: o.ref || undefined, accept_warnings: accept });
  const suppliers = sp.data?.suppliers ?? [];
  const name = (id: string) => suppliers.find((s) => s.id === id)?.name ?? id;
  return (
    <div className="grid gap-5" data-testid="dops-contracts">
      <section>
        <PanelHead title={t("dops.fw.title")} hint={t("dops.fw.hint")} />
        <Card className="grid gap-2.5" testid="dops-fw-form">
          <div className="grid gap-2.5 sm:grid-cols-3">
            <Field label={t("dops.fw.supplier")}><select value={f.supplier_id} onChange={(e) => setF({ ...f, supplier_id: e.target.value })} className={sel}><option value="">—</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
            <Field label={t("dops.fw.name")}><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className={inputCls} /></Field>
            <Field label={t("dops.fw.ceiling")}><input type="number" min={0} value={f.ceiling} onChange={(e) => setF({ ...f, ceiling: e.target.value })} className={inputCls} /></Field>
            <Field label={t("dops.fw.from")}><input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} className={inputCls} /></Field>
            <Field label={t("dops.fw.to")}><input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} className={inputCls} /></Field>
            <Field label={t("dops.fw.categories")} hint={t("dops.fw.categoriesHint")}><input value={f.categories} onChange={(e) => setF({ ...f, categories: e.target.value })} className={inputCls} /></Field>
          </div>
          <div><button type="button" className={btnPrimary} disabled={!f.supplier_id || !f.name.trim() || !f.ceiling || !f.to || act.busy} onClick={() => act.run(async () => { await deptopsApi.saveFramework({ office_id: officeId, supplier_id: f.supplier_id, name: f.name, ceiling: toCents(Number(f.ceiling)), currency: f.currency, from: f.from, to: f.to, categories: f.categories.split(",").map((x) => x.trim()).filter(Boolean) }); setF({ ...f, name: "", ceiling: "", categories: "" }); reloadAll(); })}>{t("dops.fw.add")}</button></div>
        </Card>
        <DopsError err={act.err} />
      </section>
      {fw.data?.frameworks.length === 0 && <Empty>{t("dops.fw.empty")}</Empty>}
      {fw.data?.frameworks.map((x) => (
        <Card key={x.id} testid="dops-fw-row" className="grid gap-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div><h3 className="text-[14px] font-semibold text-ink">{x.name}</h3><p className="text-[12px] text-mute">{name(x.supplier_id)} · {x.from} → {x.to}</p></div>
            <div className="flex items-center gap-1.5"><Pill tone={x.status === "active" ? "ok" : x.status === "expiring" || x.status === "not_started" ? "warn" : "bad"}>{t(`dops.fw.s.${x.status}`)}</Pill>
              {!x.closed && <button type="button" className={btnGhost} onClick={() => act.run(async () => { await deptopsApi.closeFramework(x.id); reloadAll(); })}>{t("dops.fw.close")}</button>}</div>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-panel2" role="img" aria-label={`${x.used_pct.toFixed(0)} %`}><div className={`h-full ${usageTone(x.used_pct) === "bad" ? "bg-red-500" : usageTone(x.used_pct) === "warn" ? "bg-amber-500" : "bg-accent"}`} style={{ width: `${Math.min(100, x.used_pct)}%` }} /></div>
          <p className="text-[12.5px] text-ink2">{t("dops.fw.used", { consumed: money(fromCents(x.consumed), x.currency), ceiling: money(fromCents(x.ceiling), x.currency), pct: x.used_pct.toFixed(0) })} · {t("dops.fw.orders", { n: x.orders })}</p>
        </Card>
      ))}
      <section>
        <PanelHead title={t("dops.ord.title")} hint={t("dops.ord.hint")} />
        <Card className="grid gap-2.5" testid="dops-ord-form">
          <div className="grid gap-2.5 sm:grid-cols-3">
            <Field label={t("dops.fw.supplier")}><select value={o.supplier_id} onChange={(e) => setO({ ...o, supplier_id: e.target.value })} className={sel}><option value="">—</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
            <Field label={t("dops.ord.category")}><input value={o.category} onChange={(e) => setO({ ...o, category: e.target.value })} className={inputCls} /></Field>
            <Field label={t("dops.ord.amount")}><input type="number" min={0} value={o.amount} onChange={(e) => setO({ ...o, amount: e.target.value })} className={inputCls} /></Field>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={btnGhost} disabled={!o.supplier_id || !o.amount || act.busy} onClick={() => act.run(async () => setRes(await deptopsApi.checkOrder(order(false))))}>{t("dops.ord.check")}</button>
            <button type="button" className={btnPrimary} disabled={!o.supplier_id || !o.amount || act.busy} data-testid="dops-ord-place" onClick={() => act.run(async () => { const r = await deptopsApi.placeOrder(order(false)); setRes(r); if (r.committed) { setO({ ...o, amount: "", ref: "" }); reloadAll(); } })}>{t("dops.ord.place")}</button>
            {res && !res.committed && !res.blocked && <button type="button" className={btnGhost} onClick={() => act.run(async () => { const r = await deptopsApi.placeOrder(order(true)); setRes(r); if (r.committed) reloadAll(); })}>{t("dops.ord.acceptWarnings")}</button>}
          </div>
          {res && <div data-testid="dops-ord-result"><p className="mb-1 text-[12.5px] font-semibold text-ink">{res.committed ? t("dops.ord.committed") : res.blocked ? t("dops.ord.blocked") : t("dops.ord.warned")}</p><ReasonList reasons={res.reasons ?? []} /></div>}
        </Card>
      </section>
      <section>
        <ul className="grid gap-1.5">
          {od.data?.orders.map((x) => (
            <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-line px-3 py-2 text-[13px]" data-testid="dops-ord-row">
              <span>{x.date} · {name(x.supplier_id)} · {x.category} · {money(fromCents(x.amount), x.currency)}</span>
              <span className="flex items-center gap-1.5"><Pill tone={x.status === "committed" ? "ok" : "mute"}>{t(`dops.ord.s.${x.status}`)}</Pill>{x.status === "committed" && <button type="button" className="text-[12px] text-mute underline" onClick={() => act.run(async () => { await deptopsApi.cancelOrder(x.id); reloadAll(); })}>{t("dops.ord.cancel")}</button>}</span>
            </li>))}
        </ul>
      </section>
    </div>
  );
}

/** «Comparativo de cotizaciones»: three quotes, weighted criteria, a recommendation that cites the offers it rests on;
 *  choosing another one asks for a reason, and a supplier with missing papers cannot be chosen. */
export function QuotesPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => deptopsApi.quotes(officeId), [officeId]);
  const act = useAction();
  const blank = () => ({ supplier: "", source: "", price: "", delivery_days: "", quality: "", payment_days: "" });
  const [title, setTitle] = useState("");
  const [rows, setRows] = useState([blank(), blank(), blank()]);
  const [fewer, setFewer] = useState("");
  const crit = [{ key: "price", kind: "lower", weight: 50 }, { key: "delivery_days", kind: "lower", weight: 20 }, { key: "quality", kind: "score", weight: 20 }, { key: "payment_days", kind: "higher", weight: 10 }];
  const upd = (i: number, k: string, v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const filled = rows.filter((r) => r.supplier.trim());
  const create = () => act.run(async () => {
    await deptopsApi.createQuote({ office_id: officeId, title, currency: "MXN", criteria: crit, fewer_reason: fewer,
      quotes: filled.map((r) => ({ supplier: r.supplier, source: { kind: "file", ref: r.source }, values: { price: Number(r.price), delivery_days: Number(r.delivery_days), quality: Number(r.quality), payment_days: Number(r.payment_days) } })) });
    setTitle(""); setRows([blank(), blank(), blank()]); setFewer(""); reload();
  });
  return (
    <div className="grid gap-5" data-testid="dops-quotes">
      <section>
        <PanelHead title={t("dops.q.title")} hint={t("dops.q.hint")} />
        <Card className="grid gap-2.5" testid="dops-q-form">
          <Field label={t("dops.q.name")}><input value={title} onChange={(e) => setTitle(e.target.value)} className={inputCls} /></Field>
          <p className="text-[12px] text-mute">{t("dops.q.weights", { w: crit.map((c) => `${t(`dops.q.c.${c.key}`)} ${c.weight} %`).join(" · ") })}{!weightsOk(crit.map((c) => c.weight)) ? " !" : ""}</p>
          {rows.map((r, i) => (
            <div key={i} className="grid gap-2 sm:grid-cols-6">
              <input placeholder={t("dops.q.supplier")} value={r.supplier} onChange={(e) => upd(i, "supplier", e.target.value)} className={`${inputCls} sm:col-span-2`} />
              <input placeholder={t("dops.q.source")} value={r.source} onChange={(e) => upd(i, "source", e.target.value)} className={inputCls} />
              {(["price", "delivery_days", "quality"] as const).map((k) => <input key={k} type="number" placeholder={t(`dops.q.c.${k}`)} value={r[k]} onChange={(e) => upd(i, k, e.target.value)} className={inputCls} />)}
              <input type="number" placeholder={t("dops.q.c.payment_days")} value={r.payment_days} onChange={(e) => upd(i, "payment_days", e.target.value)} className={inputCls} />
            </div>))}
          {filled.length < 3 && <Field label={t("dops.q.fewer")} hint={t("dops.q.fewerHint")}><input value={fewer} onChange={(e) => setFewer(e.target.value)} className={inputCls} /></Field>}
          <div><button type="button" className={btnPrimary} disabled={!title.trim() || filled.length < 1 || filled.some((r) => !r.source.trim()) || (filled.length < 3 && !fewer.trim()) || act.busy} onClick={create}>{t("dops.q.create")}</button></div>
          <DopsError err={act.err} />
        </Card>
      </section>
      <DopsError err={err} onRetry={reload} />
      {!data && !err && <Loading rows={3} />}
      {data?.comparisons.length === 0 && <Empty>{t("dops.q.empty")}</Empty>}
      {data?.comparisons.map((c) => <QuoteCard key={c.id} c={c} busy={act.busy} onDecide={(chosen, why) => act.run(async () => { await deptopsApi.decideQuote(c.id, chosen, why); reload(); })} />)}
    </div>
  );
}

function QuoteCard({ c, busy, onDecide }: { c: Comparison; busy: boolean; onDecide: (chosen: number, why: string) => void }) {
  const { t } = useT();
  const s = c.scored;
  return (
    <Card testid="dops-q-card" className="grid gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-[14px] font-semibold text-ink">{c.title}</h3><Pill tone={c.status === "decided" ? "ok" : "info"}>{t(`dops.q.s.${c.status}`)}</Pill></div>
      <div className="overflow-x-auto"><table className="w-full text-[13px]"><thead className="text-left text-[12px] text-mute"><tr><th className="py-1 pr-3">{t("dops.q.supplier")}</th>{c.criteria.map((k) => <th key={k.key} className="px-2 py-1 text-right">{t(`dops.q.c.${k.key}`)} ({k.weight} %)</th>)}<th className="px-2 py-1 text-right">{t("dops.q.total")}</th><th /></tr></thead>
        <tbody>{c.quotes.map((q, i) => (
          <tr key={i} className={`border-t border-line ${s.recommended === i ? "bg-accent-soft" : ""}`}>
            <td className="py-1.5 pr-3">{q.supplier}{s.recommended === i && <span className="ml-2"><Pill tone="info">{t("dops.q.recommended")}</Pill></span>}{!s.eligible[i] && <span className="ml-2"><Pill tone="bad">{t("dops.q.notEligible")}</Pill></span>}</td>
            {c.criteria.map((k, j) => <td key={k.key} className="px-2 text-right">{q.values[k.key]} <span className="text-mute">({(s.scores[i]?.[j] ?? 0).toFixed(0)})</span></td>)}
            <td className="px-2 text-right font-semibold">{(s.totals[i] ?? 0).toFixed(1)}</td>
            <td className="pl-2 text-right">{c.status !== "decided" && s.eligible[i] && <button type="button" className={btnGhost} disabled={busy} onClick={() => { const why = s.recommended === i ? "" : window.prompt(t("dops.q.whyOther")) ?? ""; if (s.recommended !== i && !why.trim()) return; onDecide(i, why); }}>{t("dops.q.choose")}</button>}</td>
          </tr>))}</tbody></table></div>
      <p className="text-[12px] text-mute">{t("dops.q.rests")}: {s.sources.map((x) => x.ref).join("; ")}</p>
      {c.fewer_reason && <p className="text-[12px] text-amber-800">{t("dops.q.fewerWhy", { why: c.fewer_reason })}</p>}
      {c.decision && <p className="text-[12.5px] text-ink2">{t("dops.q.decided", { who: c.quotes[c.decision.chosen]?.supplier ?? "", at: c.decision.at.slice(0, 10) })}{c.decision.justification ? ` · ${c.decision.justification}` : ""}</p>}
    </Card>
  );
}

/** «Gasto contra presupuesto»: what is committed in purchases against the budget by department and category. */
export function SpendPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [year, setYear] = useState(new Date().getFullYear());
  const { data, err, reload } = useLoad(() => deptopsApi.spend(officeId, year), [officeId, year]);
  const act = useAction();
  const [b, setB] = useState({ category: "", amount: "" });
  return (
    <div className="grid gap-5" data-testid="dops-spend">
      <section>
        <PanelHead title={t("dops.sp.title")} hint={t("dops.sp.hint")} actions={<input aria-label={t("dops.fpa.year")} type="number" value={year} onChange={(e) => setYear(Number(e.target.value))} className={`${inputCls} w-24`} />} />
        <DopsError err={err} onRetry={reload} />
        {!data && !err && <Loading rows={3} />}
        {data && data.rows.length === 0 && <Empty>{t("dops.sp.empty")}</Empty>}
        {data && data.rows.length > 0 && (
          <div className="overflow-x-auto rounded-[10px] border border-line"><table className="w-full text-[13px]"><thead className="bg-panel2 text-left text-[12px] text-mute"><tr><th className="px-3 py-2">{t("dops.fpa.category")}</th><th className="px-3 py-2 text-right">{t("dops.fpa.budget")}</th><th className="px-3 py-2 text-right">{t("dops.sp.committed")}</th><th className="px-3 py-2 text-right">{t("dops.sp.remaining")}</th><th className="px-3 py-2" /></tr></thead>
            <tbody>{data.rows.map((r) => (
              <tr key={`${r.dept_id}:${r.category}`} className="border-t border-line" data-testid="dops-spend-row"><td className="px-3 py-2">{r.category}</td><td className="px-3 py-2 text-right">{r.no_budget ? "—" : money(fromCents(r.budget), r.currency)}</td><td className="px-3 py-2 text-right">{money(fromCents(r.committed), r.currency)}</td><td className="px-3 py-2 text-right">{r.no_budget ? "—" : money(fromCents(r.remaining), r.currency)}</td>
                <td className="px-3 py-2"><Pill tone={r.no_budget ? "warn" : r.status === "over" ? "bad" : r.status === "warn" ? "warn" : "ok"}>{r.no_budget ? t("dops.sp.noBudget") : t(`dops.sp.s.${r.status}`)}</Pill></td></tr>))}</tbody></table></div>
        )}
      </section>
      <Card className="flex flex-wrap items-end gap-2.5">
        <Field label={t("dops.fpa.category")}><input value={b.category} onChange={(e) => setB({ ...b, category: e.target.value })} className={inputCls} /></Field>
        <Field label={t("dops.sp.yearBudget")}><input type="number" min={0} value={b.amount} onChange={(e) => setB({ ...b, amount: e.target.value })} className={inputCls} /></Field>
        <button type="button" className={btnPrimary} disabled={!b.category.trim() || !b.amount || act.busy} onClick={() => act.run(async () => { await deptopsApi.putSpendBudget({ office_id: officeId, dept_id: officeId, category: b.category, year, amount: toCents(Number(b.amount)), currency: "MXN" }); setB({ category: "", amount: "" }); reload(); })}>{t("dops.save")}</button>
      </Card>
      <DopsError err={act.err} />
    </div>
  );
}
