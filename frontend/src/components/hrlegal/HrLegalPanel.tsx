"use client";
import type { ConceptId } from "@/lib/conceptRegistry";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useRef, useState } from "react";
import { trOrKey, useT } from "@/lib/i18n";
import { argVars, codeKey } from "@/lib/serverText";
import { ApiError } from "@/lib/api";
import { hrLegalApi } from "@/lib/hrLegalApi";
import { officesApi } from "@/lib/officesApi";
import {
  caseTypeKey, caseTypes, contractTone, deniedKey, envelopeKey, findingKey, findingSummary, missingKeys, nameOf, noticeMsg, orderFindings, packBadge, peopleOf,
  type CaseRow, type Contract, type Envelope, type Extracted, type Msg, type PackStatus, type PayReview, type PersonOpt, type Tone,
} from "@/lib/hrLegalLogic";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

const TABS = ["contracts", "transparency", "payroll", "cases", "signing"] as const;
type Tab = (typeof TABS)[number];
const HL_HELP: Partial<Record<Tab, ConceptId>> = { transparency: "transparencyPack", cases: "confidentialCases", signing: "eSignature" };

const tone: Record<Tone, string> = { ok: "text-ok", warn: "text-warn", bad: "text-err", mute: "text-mute" };
const inputCls = "min-h-9 rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink";

interface Dept { id: string; name: string }
/** Departments and people for the pickers: the company's offices and who is in them. */
function useDirectory() {
  const [depts, setDepts] = useState<Dept[]>([]);
  const [people, setPeople] = useState<PersonOpt[]>([]);
  useEffect(() => {
    let live = true;
    officesApi.list().then((r) => {
      if (!live) return;
      setDepts(r.offices.map((o) => ({ id: o.id, name: o.path || o.name })));
      setPeople(peopleOf(r.offices));
    }).catch(() => undefined);
    return () => { live = false; };
  }, []);
  return { depts, people };
}

function useMsg() {
  const { t } = useT();
  return (m: Msg) => t(m.key, m.p);
}

/** What a screen of this page says when the server answered «not yours»: a sentence, never a code. */
function Denied({ err }: { err: unknown }) {
  const { t } = useT();
  const k = err instanceof ApiError ? deniedKey(err.status) : "";
  if (k) return <p className="rounded-[10px] border border-line bg-panel2 px-3 py-2 text-xs text-ink2" data-testid="hr-denied">{t(k)}</p>;
  return <ErrorNote err={err} />;
}

function useLoad<T>(fn: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const reload = useCallback(async () => {
    try { setData(await fn()); setErr(null); } catch (e) { setErr(e); }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { void reload(); }, [reload]);
  return { data, err, reload };
}

/** A real dialog (not window.prompt): asks for a short note and confirms or cancels. Escape cancels. */
function NoteDialog({ onConfirm, onCancel }: { onConfirm: (note: string) => void; onCancel: () => void }) {
  const { t } = useT();
  const [note, setNote] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onCancel(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onCancel]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/30 p-4" onClick={onCancel}>
      <div role="dialog" aria-modal="true" aria-labelledby="hl-dlg-title" data-testid="hr-note-dialog" onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-[10px] border border-line bg-panel p-4 shadow-lg">
        <h2 id="hl-dlg-title" className="text-sm font-semibold text-ink">{t("hl.dlg.title")}</h2>
        <p className="mt-1 text-xs text-ink2">{t("hl.dlg.hint")}</p>
        <textarea ref={ref} value={note} onChange={(e) => setNote(e.target.value)} rows={3} placeholder={t("hl.dlg.ph")} aria-label={t("hl.dlg.ph")}
          className={`${inputCls} mt-2 w-full py-2`} />
        <div className="mt-3 flex justify-end gap-2">
          <Btn onClick={onCancel}>{t("hl.dlg.cancel")}</Btn>
          <Btn kind="primary" disabled={note.trim().length < 3} onClick={() => onConfirm(note.trim())} data-testid="hr-note-ok">{t("hl.dlg.ok")}</Btn>
        </div>
      </div>
    </div>
  );
}

function DeptSelect({ depts, value, onChange }: { depts: Dept[]; value: string; onChange: (v: string) => void }) {
  const { t } = useT();
  return (
    <select className={inputCls} value={value} onChange={(e) => onChange(e.target.value)} aria-label={t("hl.c.dept")}>
      <option value="">{t("hl.c.dept.pick")}</option>
      {depts.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
    </select>
  );
}

function PersonSelect({ people, value, onChange }: { people: PersonOpt[]; value: string; onChange: (v: string) => void }) {
  const { t } = useT();
  return (
    <select className={inputCls} value={value} onChange={(e) => onChange(e.target.value)} aria-label={t("hl.c.owner")}>
      <option value="">{t("hl.c.owner.pick")}</option>
      {people.map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}
    </select>
  );
}

function Contracts({ depts, people }: { depts: Dept[]; people: PersonOpt[] }) {
  const { t } = useT();
  const msg = useMsg();
  const { data, err, reload } = useLoad(() => hrLegalApi.contracts());
  const [path, setPath] = useState("");
  const [x, setX] = useState<Extracted | null>(null);
  const [form, setForm] = useState({ dept: "", title: "", owner: "" });
  const [e2, setE2] = useState<unknown>(null);
  const extract = async () => {
    try { setE2(null); setX((await hrLegalApi.extract(path)).extracted); } catch (e) { setE2(e); }
  };
  const save = async (confirm: boolean) => {
    if (!x) return;
    try {
      setE2(null);
      await hrLegalApi.saveContract({ dept_id: form.dept, title: form.title || path.split("/").pop(), owner: form.owner, parties: x.parties, start: x.start, end: x.end,
        term_months: x.term_months, notice_days: x.notice_days, auto_renew: x.auto_renew, amount: x.amount, currency: x.currency, source: path, citations: x.citations, confirm });
      setX(null); setPath(""); await reload();
    } catch (e) { setE2(e); }
  };
  const missing = x ? missingKeys(x).map((k) => t(k)).join(", ") : "";
  return (
    <div className="space-y-4">
      <div className="rounded-[10px] border border-line bg-panel p-3">
        <div className="mb-2 text-sm font-medium text-ink">{t("hl.c.read.title")}</div>
        <div className="flex flex-wrap gap-2">
          <input className={`${inputCls} min-w-64 flex-1`} placeholder={t("hl.c.path.ph")} value={path} onChange={(e) => setPath(e.target.value)} aria-label={t("hl.c.path.aria")} />
          <Btn kind="primary" onClick={extract} disabled={!path}>{t("hl.c.extract")}</Btn>
        </div>
        {x && (
          <div className="mt-3 space-y-2 text-xs text-ink2" data-testid="hr-extracted">
            <p>{t("hl.c.ex.line", { end: x.end || "—", notice: x.notice_days ? t("hl.days", { n: x.notice_days }) : "—", auto: x.auto_renew ? t("hl.yes") : t("hl.c.ex.autoNo") })}</p>
            {Object.entries(x.citations).map(([k, v]) => <p key={k} className="italic text-mute">{t("hl.c.ex.cite", { text: v })}</p>)}
            {missing && <p className="text-warn">{t("hl.missing.prefix", { list: missing })}</p>}
            <div className="flex flex-wrap gap-2">
              <DeptSelect depts={depts} value={form.dept} onChange={(v) => setForm({ ...form, dept: v })} />
              <PersonSelect people={people} value={form.owner} onChange={(v) => setForm({ ...form, owner: v })} />
              <input className={inputCls} placeholder={t("hl.c.title")} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} aria-label={t("hl.c.title")} />
              <Btn onClick={() => save(false)}>{t("hl.c.save")}</Btn>
              <Btn kind="ok" disabled={!form.dept || !form.owner} onClick={() => save(true)}>{t("hl.c.confirm")}</Btn>
            </div>
          </div>
        )}
        <ErrorNote err={e2} className="mt-2" />
      </div>
      {err ? <Denied err={err} /> : !data ? <Loading /> : data.contracts.length === 0 ? <p className="text-sm text-mute">{t("hl.c.empty")}</p> : (
        <table className="w-full text-left text-[13px]">
          <thead className="text-xs text-mute"><tr><th className="py-1">{t("hl.c.col.contract")}</th><th>{t("hl.c.col.end")}</th><th>{t("hl.c.col.notice")}</th><th>{t("hl.c.col.renewal")}</th><th>{t("hl.c.col.owner")}</th></tr></thead>
          <tbody>{data.contracts.map((c: Contract) => (
            <tr key={c.id} className="border-t border-line align-top" data-testid={`hr-contract-${c.id}`}>
              <td className="py-2 font-medium text-ink">{c.title}{!c.confirmed && <span className="ml-2 text-xs text-warn">{t("hl.c.unconfirmed")}</span>}</td>
              <td>{c.end || "—"}</td>
              <td className={tone[contractTone(c)]}>{msg(noticeMsg(c.days_to_notice))}</td>
              <td>{c.auto_renew ? t("hl.c.renew.auto") : t("hl.c.renew.manual")}</td>
              <td>{c.no_owner ? <span className="text-err">{t("hl.c.noowner")}</span> : nameOf(people, c.owner, t("hl.c.noowner"))}</td>
            </tr>))}</tbody>
        </table>
      )}
    </div>
  );
}

function Transparency() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => hrLegalApi.packs());
  const [e2, setE2] = useState<unknown>(null);
  const act = async (fn: () => Promise<unknown>) => { try { setE2(null); await fn(); await reload(); } catch (e) { setE2(e); } };
  const today = new Date().toISOString().slice(0, 10);
  return (
    <div className="space-y-3">
      <p className="text-xs text-ink2">{t("hl.t.intro")}</p>
      <ErrorNote err={e2} />
      {err ? <Denied err={err} /> : !data ? <Loading /> : data.agents.length === 0 ? <p className="text-sm text-mute">{t("hl.t.none")}</p> : data.agents.map((p: PackStatus) => {
        const b = packBadge(p);
        return (
          <div key={p.agent_id} className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-panel p-3" data-testid={`hr-pack-${p.agent_id}`}>
            <div className="min-w-48 flex-1"><div className="text-sm font-medium text-ink">{p.agent_name}</div><div className={`text-xs ${tone[b.tone]}`}>{t(b.key)}{p.version ? ` · ${t("hl.t.version", { n: p.version })}` : ""}</div></div>
            <Btn onClick={() => act(() => hrLegalApi.generatePack(p.agent_id))}>{t("hl.t.generate")}</Btn>
            <Btn onClick={() => act(() => hrLegalApi.downloadPack(p.agent_id, "docx"))} disabled={!p.version}>{t("hl.t.word")}</Btn>
            <Btn onClick={() => act(() => hrLegalApi.downloadPack(p.agent_id, "pdf"))} disabled={!p.version}>{t("hl.t.pdf")}</Btn>
            <Btn onClick={() => act(() => hrLegalApi.signPack(p.agent_id))} disabled={!p.version}>{t("hl.t.sign")}</Btn>
            <Btn kind="ok" disabled={!p.version} onClick={() => act(() => hrLegalApi.deliverPack(p.agent_id, t("hl.t.to"), today, ""))}>{t("hl.t.deliver")}</Btn>
          </div>
        );
      })}
    </div>
  );
}

function Payroll() {
  const { t } = useT();
  const msg = useMsg();
  const { data, err, reload } = useLoad(() => hrLegalApi.payrollReviews());
  const [period, setPeriod] = useState("");
  const [country, setCountry] = useState("MX");
  const [file, setFile] = useState<File | null>(null);
  const [e2, setE2] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState<{ review: string; idx: number } | null>(null);
  const run = async () => {
    if (!file) return;
    setBusy(true);
    try { setE2(null); await hrLegalApi.runPayroll(period, country, file); setFile(null); await reload(); } catch (e) { setE2(e); } finally { setBusy(false); }
  };
  const resolve = async (note: string) => {
    const a = asking; setAsking(null);
    if (!a) return;
    try { setE2(null); await hrLegalApi.resolveFinding(a.review, a.idx, note); await reload(); } catch (e) { setE2(e); }
  };
  return (
    <div className="space-y-4">
      <p className="text-xs text-ink2">{t("hl.p.intro")}</p>
      <div className="flex flex-wrap gap-2 rounded-[10px] border border-line bg-panel p-3">
        <input className={inputCls} placeholder={t("hl.p.period.ph")} value={period} onChange={(e) => setPeriod(e.target.value)} aria-label={t("hl.p.period.aria")} />
        <select className={inputCls} value={country} onChange={(e) => setCountry(e.target.value)} aria-label={t("hl.p.country.aria")}>
          <option value="MX">{t("hl.p.country.MX")}</option><option value="ES">{t("hl.p.country.ES")}</option>
        </select>
        <input type="file" accept=".xlsx,.csv,.xml" onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-label={t("hl.p.file.aria")} className="text-xs" />
        <Btn kind="primary" onClick={run} disabled={!file || !period || busy}>{t("hl.p.run")}</Btn>
      </div>
      <ErrorNote err={e2} />
      {err ? <Denied err={err} /> : !data ? <Loading /> : data.reviews.map((r: PayReview) => (
        <div key={r.id} className="rounded-[10px] border border-line bg-panel p-3" data-testid={`hr-review-${r.id}`}>
          <div className="text-sm font-medium text-ink">{t("hl.p.title", { period: r.period, n: r.employees })}</div>
          <div className="text-xs text-ink2">{msg(findingSummary(r))}{r.compared_with ? ` ${t("hl.p.compared", { with: r.compared_with })}` : ""}</div>
          {(r.note_codes ?? []).map((n) => <div key={n} className="text-xs text-mute">{trOrKey(codeKey("hl.pn.", n), "hl.pn.other")}</div>)}
          <ul className="mt-2 space-y-1">
            {orderFindings(r.findings).map((f) => {
              const idx = r.findings.indexOf(f);
              return (
                <li key={`${f.code}-${f.employee}-${idx}`} className={`flex flex-wrap items-center gap-2 text-[13px] ${f.resolved ? "text-mute line-through" : ""}`}>
                  <span className={f.severity === "alert" ? "text-err" : f.severity === "warning" ? "text-warn" : "text-mute"}>{t(findingKey(f.code))}</span>
                  <span className="font-mono text-xs">{f.employee}</span><span className="flex-1 text-ink2">{trOrKey(codeKey("hl.fm.", f.key || f.code), "hl.fm.other", argVars(f.args))}</span>
                  {!f.resolved && <Btn onClick={() => setAsking({ review: r.id, idx })}>{f.needs_other ? t("hl.p.confirm.other") : t("hl.p.confirm.mark")}</Btn>}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      {asking && <NoteDialog onConfirm={(n) => void resolve(n)} onCancel={() => setAsking(null)} />}
    </div>
  );
}

function Cases({ people }: { people: PersonOpt[] }) {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => hrLegalApi.cases());
  const [f, setF] = useState({ type: "investigation", title: "", reason: "" });
  const [circle, setCircle] = useState<string[]>([]);
  const [e2, setE2] = useState<unknown>(null);
  const toggle = (id: string) => setCircle((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  const open = async () => {
    try { setE2(null); await hrLegalApi.openCase(f.type, f.title, f.reason, circle); setF({ ...f, title: "", reason: "" }); setCircle([]); await reload(); } catch (e) { setE2(e); }
  };
  return (
    <div className="space-y-4">
      <p className="text-xs text-ink2">{t("hl.k.intro")}</p>
      {err ? <Denied err={err} /> : !data ? <Loading /> : (
        <>
          {data.can_open && (
            <div className="space-y-2 rounded-[10px] border border-line bg-panel p-3">
              <div className="flex flex-wrap gap-2">
                <select className={inputCls} value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })} aria-label={t("hl.k.type.aria")}>{caseTypes().map((k) => <option key={k} value={k}>{t(caseTypeKey(k))}</option>)}</select>
                <input className={inputCls} placeholder={t("hl.k.title.ph")} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} aria-label={t("hl.k.title.ph")} />
                <input className={`${inputCls} min-w-64 flex-1`} placeholder={t("hl.k.reason.ph")} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} aria-label={t("hl.k.reason.ph")} />
              </div>
              <fieldset className="text-xs text-ink2">
                <legend className="mb-1 font-medium text-ink">{t("hl.k.circle")}</legend>
                <div className="flex max-h-32 flex-wrap gap-x-4 gap-y-1 overflow-y-auto">
                  {people.map((p) => (
                    <label key={p.user_id} className="flex items-center gap-1.5">
                      <input type="checkbox" checked={circle.includes(p.user_id)} onChange={() => toggle(p.user_id)} />{p.name}
                    </label>
                  ))}
                </div>
              </fieldset>
              <Btn kind="primary" onClick={open} disabled={!f.title || f.reason.length < 10}>{t("hl.k.open")}</Btn>
            </div>
          )}
          <ErrorNote err={e2} />
          {data.cases.length === 0 ? <p className="text-sm text-mute">{t("hl.k.none")}</p> : data.cases.map((c: CaseRow) => (
            <div key={c.id} className="rounded-[10px] border border-line bg-panel p-3 text-sm" data-testid={`hr-case-${c.id}`}>
              <span className="font-medium text-ink">{c.title}</span>{" "}
              <span className="text-xs text-mute">{t(caseTypeKey(c.type))} · {c.status === "open" ? t("hl.k.st.open") : t("hl.k.st.closed")}{c.legal_hold ? ` · ${t("hl.k.hold")}` : ""}</span>
            </div>
          ))}
        </>
      )}
    </div>
  );
}

function Signing() {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => hrLegalApi.envelopes());
  const [e2, setE2] = useState<unknown>(null);
  const act = async (fn: () => Promise<unknown>) => { try { setE2(null); await fn(); await reload(); } catch (e) { setE2(e); } };
  return (
    <div className="space-y-3">
      <p className="text-xs text-ink2">{t("hl.s.intro")}</p>
      <ErrorNote err={e2} />
      {err ? <Denied err={err} /> : !data ? <Loading /> : data.envelopes.length === 0 ? <p className="text-sm text-mute">{t("hl.s.none")}</p> : data.envelopes.map((e: Envelope) => (
        <div key={e.id} className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-panel p-3" data-testid={`hr-envelope-${e.id}`}>
          <div className="min-w-48 flex-1"><div className="text-sm font-medium text-ink">{e.title}</div><div className="text-xs text-ink2">{t(envelopeKey(e))}{e.signed_path ? ` · ${e.signed_path}` : ""}</div></div>
          {(e.status === "draft" || e.status === "failed") && <Btn kind="ok" onClick={() => act(() => hrLegalApi.approveEnvelope(e.id))}>{t("hl.s.approve")}</Btn>}
          {e.status === "sent" && <Btn onClick={() => act(() => hrLegalApi.refreshEnvelope(e.id))}>{t("hl.s.check")}</Btn>}
        </div>
      ))}
    </div>
  );
}

/** «Jurídico y RR. HH.»: contract calendar, transparency pack, payroll pre-review, confidential cases and e-signature. */
export function HrLegalPanel() {
  const { t } = useT();
  const [tab, setTab] = useState<Tab>("contracts");
  const { depts, people } = useDirectory();
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4" data-testid="hr-legal">
      <div>
        <h1 className="text-lg font-semibold text-ink">{t("hl.title")}</h1>
        <p className="text-xs text-ink2">{t("hl.desc")}</p>
      </div>
      <div role="tablist" className="flex flex-wrap gap-1 border-b border-line">
        {TABS.map((k) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={`min-h-10 px-3 text-sm ${tab === k ? "border-b-2 border-accent font-medium text-accent" : "text-ink2 hover:text-ink"}`}>{t(`hl.tab.${k}`)}</button>
        ))}
      </div>
      {HL_HELP[tab] && <p className="flex items-center gap-1 text-xs text-mute">{t(`hl.tab.${tab}`)}<ConceptHelp id={HL_HELP[tab]} /></p>}
      {tab === "contracts" && <Contracts depts={depts} people={people} />}
      {tab === "transparency" && <Transparency />}
      {tab === "payroll" && <Payroll />}
      {tab === "cases" && <Cases people={people} />}
      {tab === "signing" && <Signing />}
    </div>
  );
}
