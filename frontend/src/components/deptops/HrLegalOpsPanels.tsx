"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { deptopsApi, type PldRule } from "@/lib/deptopsApi";
import { bandTone, nomCountsOk, NOM_CATEGORIES, NOM_LEVELS, NOM_MIN_GROUP, noticeTone, repseTone } from "@/lib/deptopsLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad, usePeople } from "../bizwork/shared";
import { AdviserNote, DopsError, sel } from "./shared";

const today = () => new Date().toISOString().slice(0, 10);

/** «Bandas salariales»: the range of each position. Confidential to the people HR names: a person who is not one of
 *  them gets nothing from the server, not even that the bands exist. */
export function BandsPanel() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => deptopsApi.bands(), []);
  const act = useAction();
  const [b, setB] = useState({ position: "", level: "", country: "MX", currency: "MXN", period: "monthly", min: "", max: "", as_of: today(), source: "" });
  const [chk, setChk] = useState({ position: "", gross: "" });
  const [out, setOut] = useState<{ found: boolean; status?: string; compa?: number } | null>(null);
  return (
    <div className="grid gap-5" data-testid="dops-bands">
      <PanelHead title={t("dops.band.title")} hint={t("dops.band.hint")} />
      <p className="text-[12px] text-mute" data-testid="dops-band-conf">{t("dops.band.conf")}</p>
      <DopsError err={err} onRetry={reload} />
      {!data && !err && <Loading rows={2} />}
      {data && (
        <>
          <Card className="grid gap-2.5" testid="dops-band-form">
            <div className="grid gap-2.5 sm:grid-cols-4">
              <Field label={t("dops.band.position")}><input value={b.position} onChange={(e) => setB({ ...b, position: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.band.level")}><input value={b.level} onChange={(e) => setB({ ...b, level: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.band.min")}><input type="number" value={b.min} onChange={(e) => setB({ ...b, min: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.band.max")}><input type="number" value={b.max} onChange={(e) => setB({ ...b, max: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.band.country")}><input value={b.country} maxLength={2} onChange={(e) => setB({ ...b, country: e.target.value.toUpperCase() })} className={inputCls} /></Field>
              <Field label={t("dops.band.currency")}><input value={b.currency} maxLength={3} onChange={(e) => setB({ ...b, currency: e.target.value.toUpperCase() })} className={inputCls} /></Field>
              <Field label={t("dops.band.period")}><select value={b.period} onChange={(e) => setB({ ...b, period: e.target.value })} className={sel}><option value="monthly">{t("dops.band.monthly")}</option><option value="annual">{t("dops.band.annual")}</option></select></Field>
              <Field label={t("dops.band.asOf")}><input type="date" value={b.as_of} onChange={(e) => setB({ ...b, as_of: e.target.value })} className={inputCls} /></Field>
            </div>
            <Field label={t("dops.band.source")} hint={t("dops.band.sourceHint")}><input value={b.source} onChange={(e) => setB({ ...b, source: e.target.value })} className={inputCls} /></Field>
            <div><button type="button" className={btnPrimary} disabled={!b.position.trim() || !b.min || !b.max || !b.source.trim() || act.busy} onClick={() => act.run(async () => { await deptopsApi.saveBand({ ...b, min: Number(b.min), max: Number(b.max) }); setB({ ...b, position: "", level: "", min: "", max: "" }); reload(); })}>{t("dops.band.add")}</button></div>
            <DopsError err={act.err} />
          </Card>
          {data.bands.length === 0 ? <Empty>{t("dops.band.empty")}</Empty> : (
            <div className="overflow-x-auto rounded-[10px] border border-line"><table className="w-full text-[13px]"><thead className="bg-panel2 text-left text-[12px] text-mute"><tr><th className="px-3 py-2">{t("dops.band.position")}</th><th className="px-3 py-2 text-right">{t("dops.band.min")}</th><th className="px-3 py-2 text-right">{t("dops.band.max")}</th><th className="px-3 py-2">{t("dops.band.asOf")}</th><th className="px-3 py-2">{t("dops.band.source")}</th></tr></thead>
              <tbody>{data.bands.map((x) => <tr key={x.id} className="border-t border-line" data-testid="dops-band-row"><td className="px-3 py-2">{x.position}{x.level ? ` · ${x.level}` : ""} <span className="text-mute">({x.country})</span></td><td className="px-3 py-2 text-right">{x.min.toLocaleString()} {x.currency}</td><td className="px-3 py-2 text-right">{x.max.toLocaleString()} {x.currency}</td><td className="px-3 py-2">{x.as_of}</td><td className="px-3 py-2 text-[12px] text-mute">{x.source}</td></tr>)}</tbody></table></div>
          )}
          <Card className="flex flex-wrap items-end gap-2.5">
            <Field label={t("dops.band.checkTitle")}><input placeholder={t("dops.band.position")} value={chk.position} onChange={(e) => setChk({ ...chk, position: e.target.value })} className={inputCls} /></Field>
            <Field label={t("dops.band.gross")}><input type="number" value={chk.gross} onChange={(e) => setChk({ ...chk, gross: e.target.value })} className={`${inputCls} w-36`} /></Field>
            <button type="button" className={btnGhost} disabled={!chk.position.trim() || !chk.gross || act.busy} onClick={() => act.run(async () => setOut(await deptopsApi.checkBand({ position: chk.position, country: b.country, currency: b.currency, period: "monthly", gross: Number(chk.gross) })))}>{t("dops.band.check")}</button>
            {out && <Pill tone={out.found ? bandTone(out.status) : "mute"}>{out.found ? t(`dops.band.r.${out.status}`) : t("dops.band.r.none")}</Pill>}
          </Card>
        </>
      )}
    </div>
  );
}

/** «NOM-035»: only aggregate results of groups of at least five people. The screen has no field for a name or an answer
 *  and the server refuses a body that carries one. It is never a tool to evaluate a person. */
export function Nom035Panel() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => deptopsApi.nom035(), []);
  const act = useAction();
  const [f, setF] = useState({ center: "", period: String(new Date().getFullYear()), respondents: "", provider: "" });
  const [lv, setLv] = useState<Record<string, Record<string, string>>>({});
  const set = (c: string, l: string, v: string) => setLv({ ...lv, [c]: { ...(lv[c] ?? {}), [l]: v } });
  const n = Number(f.respondents);
  const counts = (c: string) => Object.fromEntries(NOM_LEVELS.map((l) => [l, Number(lv[c]?.[l] ?? 0)]));
  const ready = n >= NOM_MIN_GROUP && f.center.trim() && NOM_CATEGORIES.every((c) => nomCountsOk(n, counts(c)));
  return (
    <div className="grid gap-5" data-testid="dops-nom035">
      <PanelHead title={t("dops.nom.title")} hint={t("dops.nom.hint", { min: NOM_MIN_GROUP })} />
      <AdviserNote />
      <DopsError err={err} onRetry={reload} />
      {!data && !err && <Loading rows={2} />}
      {data && (
        <>
          <Card className="grid gap-2.5" testid="dops-nom-form">
            <div className="grid gap-2.5 sm:grid-cols-4">
              <Field label={t("dops.nom.center")}><input value={f.center} onChange={(e) => setF({ ...f, center: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.nom.period")}><input value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.nom.respondents")} hint={t("dops.nom.min", { min: NOM_MIN_GROUP })}><input type="number" min={0} value={f.respondents} onChange={(e) => setF({ ...f, respondents: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.nom.provider")}><input value={f.provider} onChange={(e) => setF({ ...f, provider: e.target.value })} className={inputCls} /></Field>
            </div>
            <div className="overflow-x-auto"><table className="w-full text-[13px]"><thead className="text-left text-[12px] text-mute"><tr><th className="py-1 pr-3">{t("dops.nom.category")}</th>{NOM_LEVELS.map((l) => <th key={l} className="px-2 py-1">{t(`dops.nom.l.${l}`)}</th>)}</tr></thead>
              <tbody>{NOM_CATEGORIES.map((c) => <tr key={c} className="border-t border-line"><td className="py-1.5 pr-3">{t(`dops.nom.c.${c}`)}</td>{NOM_LEVELS.map((l) => <td key={l} className="px-1"><input aria-label={`${c} ${l}`} type="number" min={0} value={lv[c]?.[l] ?? ""} onChange={(e) => set(c, l, e.target.value)} className={`${inputCls} w-16`} /></td>)}</tr>)}</tbody></table></div>
            <div><button type="button" className={btnPrimary} disabled={!ready || act.busy} onClick={() => act.run(async () => { await deptopsApi.saveNom035({ center: f.center, period: f.period, respondents: n, provider: f.provider, levels: Object.fromEntries(NOM_CATEGORIES.map((c) => [c, Object.fromEntries(Object.entries(counts(c)).filter(([, v]) => v > 0))])) }); setLv({}); setF({ ...f, center: "", respondents: "" }); reload(); })}>{t("dops.nom.save")}</button></div>
            <DopsError err={act.err} />
          </Card>
          {data.results.length === 0 ? <Empty>{t("dops.nom.empty")}</Empty> : (
            <ul className="grid gap-2">{data.results.map((r) => (
              <li key={r.id}><Card testid="dops-nom-row" className="grid gap-1"><p className="text-[13.5px] font-semibold text-ink">{r.center} · {r.period} <span className="font-normal text-mute">({t("dops.nom.people", { n: r.respondents })})</span></p>
                <p className="text-[12.5px] text-ink2">{Object.entries(r.levels).map(([c, l]) => `${t(`dops.nom.c.${c}`)}: ${Object.entries(l).map(([k, v]) => `${t(`dops.nom.l.${k}`)} ${Math.round((v / r.respondents) * 100)} %`).join(", ")}`).join(" · ")}</p></Card></li>))}</ul>
          )}
        </>
      )}
    </div>
  );
}

const ACTIVITIES = ["real_estate", "vehicles", "jewelry_metals", "art_antiques", "donations", "gaming", "credit_cards_services", "armoring", "professional_services", "systematic_communication", "suspicion_communication", "other"];

/** «Avisos PLD»: the operations a company records, the notices they give rise to and their deadlines. The thresholds are
 *  the company's own, loaded and confirmed by its adviser: the product ships none. */
export function PldPanel() {
  const { t } = useT();
  const st = useLoad(() => deptopsApi.pldSettings(), []);
  const nt = useLoad(() => deptopsApi.pldNotices(), []);
  const act = useAction();
  const [op, setOp] = useState({ country: "MX", activity: "vehicles", date: today(), client: "", amount: "", currency: "MXN" });
  const [rule, setRule] = useState({ country: "MX", activity: "vehicles", threshold_uma: "", deadline_day: "17", source: "", confirmed: false });
  const [uma, setUma] = useState({ value: "", asOf: today(), source: "" });
  const reloadAll = () => { st.reload(); nt.reload(); };
  const saveRule = () => act.run(async () => {
    const cur = st.data ?? { uma_value: 0, uma_currency: "MXN", uma_as_of: "", uma_source: "", rules: [] as PldRule[] };
    const rules = [...cur.rules.filter((r) => !(r.country === rule.country && r.activity === rule.activity)), { country: rule.country, activity: rule.activity, threshold_uma: Number(rule.threshold_uma), deadline_day: Number(rule.deadline_day), source: rule.source, confirmed: rule.confirmed }];
    await deptopsApi.putPldSettings({ ...cur, uma_value: uma.value ? Number(uma.value) : cur.uma_value, uma_as_of: uma.value ? uma.asOf : cur.uma_as_of, uma_source: uma.value ? uma.source : cur.uma_source, rules });
    reloadAll();
  });
  return (
    <div className="grid gap-5" data-testid="dops-pld">
      <PanelHead title={t("dops.pld.title")} hint={t("dops.pld.hint")} />
      <AdviserNote />
      <DopsError err={st.err ?? nt.err} onRetry={reloadAll} />
      {!st.data && !st.err && <Loading rows={2} />}
      {st.data && (
        <>
          <section>
            <h3 className="mb-1.5 text-[13px] font-semibold text-ink">{t("dops.pld.rules")}</h3>
            {st.data.rules.length === 0 && <Empty>{t("dops.pld.noRules")}</Empty>}
            <ul className="grid gap-1.5">{st.data.rules.map((r) => <li key={`${r.country}${r.activity}`} className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-line px-3 py-2 text-[13px]" data-testid="dops-pld-rule"><span>{r.country} · {t(`dops.pld.a.${r.activity}`)} · {r.threshold_uma ? t("dops.pld.uma", { n: r.threshold_uma }) : t("dops.pld.noThreshold")}</span><Pill tone={r.confirmed ? "ok" : "warn"}>{r.confirmed ? t("dops.pld.confirmed") : t("dops.pld.unconfirmed")}</Pill></li>)}</ul>
            <Card className="mt-2 grid gap-2.5" testid="dops-pld-rule-form">
              <div className="grid gap-2.5 sm:grid-cols-4">
                <Field label={t("dops.pld.country")}><input value={rule.country} maxLength={2} onChange={(e) => setRule({ ...rule, country: e.target.value.toUpperCase() })} className={inputCls} /></Field>
                <Field label={t("dops.pld.activity")}><select value={rule.activity} onChange={(e) => setRule({ ...rule, activity: e.target.value })} className={sel}>{ACTIVITIES.map((a) => <option key={a} value={a}>{t(`dops.pld.a.${a}`)}</option>)}</select></Field>
                <Field label={t("dops.pld.threshold")}><input type="number" min={0} value={rule.threshold_uma} onChange={(e) => setRule({ ...rule, threshold_uma: e.target.value })} className={inputCls} /></Field>
                <Field label={t("dops.pld.deadlineDay")}><input type="number" min={0} max={31} value={rule.deadline_day} onChange={(e) => setRule({ ...rule, deadline_day: e.target.value })} className={inputCls} /></Field>
              </div>
              <div className="grid gap-2.5 sm:grid-cols-3">
                <Field label={t("dops.pld.umaValue")} hint={t("dops.pld.umaHint", { v: st.data.uma_value || 0 })}><input type="number" min={0} value={uma.value} onChange={(e) => setUma({ ...uma, value: e.target.value })} className={inputCls} /></Field>
                <Field label={t("dops.pld.umaAsOf")}><input type="date" value={uma.asOf} onChange={(e) => setUma({ ...uma, asOf: e.target.value })} className={inputCls} /></Field>
                <Field label={t("dops.pld.umaSource")}><input value={uma.source} onChange={(e) => setUma({ ...uma, source: e.target.value })} className={inputCls} /></Field>
              </div>
              <Field label={t("dops.pld.source")} hint={t("dops.pld.sourceHint")}><input value={rule.source} onChange={(e) => setRule({ ...rule, source: e.target.value })} className={inputCls} /></Field>
              <label className="flex items-center gap-1.5 text-[12.5px] text-ink2"><input type="checkbox" checked={rule.confirmed} onChange={(e) => setRule({ ...rule, confirmed: e.target.checked })} />{t("dops.pld.confirm")}</label>
              <div><button type="button" className={btnPrimary} disabled={!rule.threshold_uma || act.busy} onClick={saveRule}>{t("dops.pld.saveRule")}</button></div>
            </Card>
          </section>
          <section>
            <h3 className="mb-1.5 text-[13px] font-semibold text-ink">{t("dops.pld.opTitle")}</h3>
            <Card className="flex flex-wrap items-end gap-2.5" testid="dops-pld-op-form">
              <Field label={t("dops.pld.activity")}><select value={op.activity} onChange={(e) => setOp({ ...op, activity: e.target.value })} className={sel}>{ACTIVITIES.map((a) => <option key={a} value={a}>{t(`dops.pld.a.${a}`)}</option>)}</select></Field>
              <Field label={t("dops.pld.date")}><input type="date" value={op.date} onChange={(e) => setOp({ ...op, date: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.pld.client")}><input value={op.client} onChange={(e) => setOp({ ...op, client: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.pld.amount")}><input type="number" min={0} value={op.amount} onChange={(e) => setOp({ ...op, amount: e.target.value })} className={`${inputCls} w-32`} /></Field>
              <button type="button" className={btnPrimary} disabled={!op.client.trim() || !op.amount || act.busy} onClick={() => act.run(async () => { await deptopsApi.recordPldOp({ ...op, amount: Number(op.amount) }); setOp({ ...op, client: "", amount: "" }); reloadAll(); })}>{t("dops.pld.record")}</button>
            </Card>
            <DopsError err={act.err} />
          </section>
          <section>
            <h3 className="mb-1.5 text-[13px] font-semibold text-ink">{t("dops.pld.notices")}</h3>
            {nt.data?.notices.length === 0 && <Empty>{t("dops.pld.noNotices")}</Empty>}
            <ul className="grid gap-2">{nt.data?.notices.map((n) => (
              <li key={n.id}><Card testid="dops-pld-notice" className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0"><p className="text-[13.5px] font-semibold text-ink">{t(`dops.pld.a.${n.activity}`)} · {n.month}</p><p className="text-[12px] text-mute">{n.due ? t("dops.pld.due", { date: n.due }) : t("dops.pld.noDue")}{n.unconfirmed ? ` · ${t("dops.pld.onUnconfirmed")}` : ""}{n.receipt ? ` · ${n.receipt}` : ""}</p></div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Pill tone={noticeTone(n.status, n.days_left)}>{n.status === "missed" ? t("dops.pld.missed", { n: Math.abs(n.days_left ?? 0) }) : t(`dops.pld.s.${n.status}`)}</Pill>
                  {n.status === "draft" && <button type="button" className={btnGhost} disabled={act.busy} onClick={() => act.run(async () => { await deptopsApi.noticeReady(n.id); reloadAll(); })}>{t("dops.pld.markReady")}</button>}
                  {(n.status === "ready" || n.status === "missed") && <button type="button" className={btnPrimary} disabled={act.busy} onClick={() => { const receipt = window.prompt(t("dops.pld.receipt")) ?? ""; if (!receipt.trim()) return; void act.run(async () => { await deptopsApi.fileNotice(n.id, receipt, today()); reloadAll(); }); }}>{t("dops.pld.file")}</button>}
                </div>
              </Card></li>))}</ul>
          </section>
        </>
      )}
    </div>
  );
}

/** «REPSE»: service providers of Mexico, with the registration, its validity and the evidence that someone looked it up. */
export function RepsePanel() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => deptopsApi.repse(), []);
  const act = useAction();
  const [f, setF] = useState({ provider: "", rfc: "", services: "", specialized: true, reg_number: "", valid_until: "" });
  return (
    <div className="grid gap-5" data-testid="dops-repse">
      <PanelHead title={t("dops.repse.title")} hint={t("dops.repse.hint")} />
      <AdviserNote />
      <DopsError err={err} onRetry={reload} />
      {!data && !err && <Loading rows={2} />}
      {data && (
        <>
          <Card className="grid gap-2.5" testid="dops-repse-form">
            <div className="grid gap-2.5 sm:grid-cols-3">
              <Field label={t("dops.repse.provider")}><input value={f.provider} onChange={(e) => setF({ ...f, provider: e.target.value })} className={inputCls} /></Field>
              <Field label="RFC"><input value={f.rfc} onChange={(e) => setF({ ...f, rfc: e.target.value.toUpperCase() })} className={inputCls} /></Field>
              <Field label={t("dops.repse.services")}><input value={f.services} onChange={(e) => setF({ ...f, services: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.repse.reg")}><input value={f.reg_number} onChange={(e) => setF({ ...f, reg_number: e.target.value })} className={inputCls} /></Field>
              <Field label={t("dops.repse.validUntil")}><input type="date" value={f.valid_until} onChange={(e) => setF({ ...f, valid_until: e.target.value })} className={inputCls} /></Field>
              <label className="flex items-center gap-1.5 self-end text-[12.5px] text-ink2"><input type="checkbox" checked={f.specialized} onChange={(e) => setF({ ...f, specialized: e.target.checked })} />{t("dops.repse.specialized")}</label>
            </div>
            <div><button type="button" className={btnPrimary} disabled={!f.provider.trim() || act.busy} onClick={() => act.run(async () => { await deptopsApi.saveRepse(f); setF({ ...f, provider: "", rfc: "", services: "", reg_number: "", valid_until: "" }); reload(); })}>{t("dops.repse.add")}</button></div>
            <DopsError err={act.err} />
          </Card>
          {data.checks.length === 0 && <Empty>{t("dops.repse.empty")}</Empty>}
          <ul className="grid gap-2">{data.checks.map((c) => (
            <li key={c.id}><Card testid="dops-repse-row" className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0"><p className="text-[13.5px] font-semibold text-ink">{c.provider}</p><p className="text-[12px] text-mute">{c.rfc}{c.reg_number ? ` · ${c.reg_number}` : ""}{c.valid_until ? ` · ${c.valid_until}` : ""}{c.verified_on ? ` · ${t("dops.repse.verifiedOn", { date: c.verified_on })}` : ""}</p></div>
              <div className="flex items-center gap-1.5">
                <Pill tone={repseTone(c.status)}>{t(`dops.repse.s.${c.status}`)}</Pill>
                {(c.status === "unverified" || c.status === "valid" || c.status === "expiring") && <button type="button" className={btnGhost} disabled={act.busy} onClick={() => { const ev = window.prompt(t("dops.repse.evidence")) ?? ""; if (!ev.trim()) return; void act.run(async () => { await deptopsApi.verifyRepse(c.id, ev, today()); reload(); }); }}>{t("dops.repse.verify")}</button>}
              </div>
            </Card></li>))}</ul>
        </>
      )}
    </div>
  );
}

/** «Quién ve las bandas»: the HR people who read the salary bands and the NOM-035 results, besides the payroll owners.
 *  Only the direction or compliance can change it (the server refuses anybody else); every change is audited. */
export function HrAccessPanel() {
  const { t } = useT();
  const people = usePeople();
  const { data, err, reload } = useLoad(() => deptopsApi.hrConfidential(), []);
  const act = useAction();
  const [sel2, setSel] = useState<string[] | null>(null);
  const cur = sel2 ?? data?.hr_confidential ?? [];
  const toggle = (id: string) => setSel(cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]);
  return (
    <div className="grid gap-5" data-testid="dops-hraccess">
      <PanelHead title={t("dops.hra.title")} hint={t("dops.hra.hint")} />
      <DopsError err={err} onRetry={reload} />
      {!data && !err && <Loading rows={2} />}
      {data && (
        <Card className="grid gap-2.5" testid="dops-hra-form">
          {people.length === 0 && <Empty>{t("dops.hra.noPeople")}</Empty>}
          <ul className="grid gap-1 sm:grid-cols-2">
            {people.map((p) => (
              <li key={p.id}><label className="flex min-h-9 items-center gap-2 text-[13px] text-ink2"><input type="checkbox" checked={cur.includes(p.id)} onChange={() => toggle(p.id)} />{p.name}</label></li>
            ))}
          </ul>
          <div className="flex items-center gap-2">
            <button type="button" className={btnPrimary} disabled={act.busy || sel2 === null} data-testid="dops-hra-save" onClick={() => act.run(async () => { await deptopsApi.setHrConfidential(cur); setSel(null); reload(); })}>{t("dops.save")}</button>
            <span className="text-[12px] text-mute">{t("dops.hra.count", { n: cur.length })}</span>
          </div>
          <DopsError err={act.err} />
        </Card>
      )}
    </div>
  );
}
