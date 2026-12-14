"use client";
import { useCallback, useEffect, useState } from "react";
import { ApiError } from "@/lib/api";
import { hrLegalApi } from "@/lib/hrLegalApi";
import {
  CASE_TYPES, FINDING_TITLE, contractTone, envelopeText, findingSummary, hrErrorText, missingText, noticeText, orderFindings, packBadge,
  type CaseRow, type Contract, type Envelope, type Extracted, type PackStatus, type PayReview, type Tone,
} from "@/lib/hrLegalLogic";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

const TABS = [
  ["contratos", "Contratos"], ["transparencia", "Transparencia"], ["nomina", "Nómina"], ["casos", "Casos confidenciales"], ["firma", "Firma electrónica"],
] as const;
type Tab = (typeof TABS)[number][0];

const tone: Record<Tone, string> = { ok: "text-ok", warn: "text-warn", bad: "text-err", mute: "text-mute" };
const inputCls = "min-h-9 rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink";

/** What a screen of this page says when the server answered "not yours": a sentence, never a code. */
function Denied({ err }: { err: unknown }) {
  if (err instanceof ApiError && (err.status === 403 || err.status === 404)) {
    return <p className="rounded-[10px] border border-line bg-panel2 px-3 py-2 text-xs text-ink2" data-testid="hr-denied">{hrErrorText(err.status)}</p>;
  }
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

function Contracts() {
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
  return (
    <div className="space-y-4">
      <div className="rounded-[10px] border border-line bg-panel p-3">
        <div className="mb-2 text-sm font-medium text-ink">Leer un contrato de la carpeta</div>
        <div className="flex flex-wrap gap-2">
          <input className={`${inputCls} min-w-64 flex-1`} placeholder="Ruta del contrato, por ejemplo /Legal/Contratos/Acme.pdf" value={path} onChange={(e) => setPath(e.target.value)} aria-label="Ruta del contrato" />
          <Btn kind="primary" onClick={extract} disabled={!path}>Leer fechas y plazos</Btn>
        </div>
        {x && (
          <div className="mt-3 space-y-2 text-xs text-ink2" data-testid="hr-extracted">
            <p>Vencimiento: <b>{x.end || "—"}</b> · Preaviso: <b>{x.notice_days ? `${x.notice_days} días` : "—"}</b> · Renovación automática: <b>{x.auto_renew ? "sí" : "no se encontró"}</b></p>
            {Object.entries(x.citations).map(([k, v]) => <p key={k} className="italic text-mute">«{v}»</p>)}
            {missingText(x) && <p className="text-warn">{missingText(x)}</p>}
            <div className="flex flex-wrap gap-2">
              <input className={inputCls} placeholder="Departamento (id)" value={form.dept} onChange={(e) => setForm({ ...form, dept: e.target.value })} aria-label="Departamento" />
              <input className={inputCls} placeholder="Responsable (id)" value={form.owner} onChange={(e) => setForm({ ...form, owner: e.target.value })} aria-label="Responsable" />
              <input className={inputCls} placeholder="Título" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} aria-label="Título" />
              <Btn onClick={() => save(false)}>Guardar para revisar</Btn>
              <Btn kind="ok" onClick={() => save(true)}>Confirmar datos</Btn>
            </div>
          </div>
        )}
        <ErrorNote err={e2} className="mt-2" />
      </div>
      {err ? <Denied err={err} /> : !data ? <Loading /> : data.contracts.length === 0 ? <p className="text-sm text-mute">Todavía no hay contratos registrados.</p> : (
        <table className="w-full text-left text-[13px]">
          <thead className="text-xs text-mute"><tr><th className="py-1">Contrato</th><th>Vence</th><th>Aviso</th><th>Renovación</th><th>Responsable</th></tr></thead>
          <tbody>{data.contracts.map((c: Contract) => (
            <tr key={c.id} className="border-t border-line align-top" data-testid={`hr-contract-${c.id}`}>
              <td className="py-2 font-medium text-ink">{c.title}{!c.confirmed && <span className="ml-2 text-xs text-warn">falta confirmar</span>}</td>
              <td>{c.end || "—"}</td>
              <td className={tone[contractTone(c)]}>{noticeText(c.days_to_notice)}</td>
              <td>{c.auto_renew ? "Automática" : "Manual"}</td>
              <td>{c.no_owner ? <span className="text-err">Sin responsable</span> : c.owner}</td>
            </tr>))}</tbody>
        </table>
      )}
    </div>
  );
}

function Transparency() {
  const { data, err, reload } = useLoad(() => hrLegalApi.packs());
  const [e2, setE2] = useState<unknown>(null);
  const act = async (fn: () => Promise<unknown>) => { try { setE2(null); await fn(); await reload(); } catch (e) { setE2(e); } };
  const today = new Date().toISOString().slice(0, 10);
  return (
    <div className="space-y-3">
      <p className="text-xs text-ink2">Un documento por agente que toca decisiones laborales, escrito desde su ficha real, para el comité de empresa, el sindicato y el DPO. Es orientación, no asesoría jurídica: revisa con tu asesor.</p>
      <ErrorNote err={e2} />
      {err ? <Denied err={err} /> : !data ? <Loading /> : data.agents.length === 0 ? <p className="text-sm text-mute">Ningún agente toca decisiones laborales.</p> : data.agents.map((p: PackStatus) => {
        const b = packBadge(p);
        return (
          <div key={p.agent_id} className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-panel p-3" data-testid={`hr-pack-${p.agent_id}`}>
            <div className="min-w-48 flex-1"><div className="text-sm font-medium text-ink">{p.agent_name}</div><div className={`text-xs ${tone[b.tone]}`}>{b.text}{p.version ? ` · versión ${p.version}` : ""}</div></div>
            <Btn onClick={() => act(() => hrLegalApi.generatePack(p.agent_id))}>Generar documento</Btn>
            <Btn onClick={() => act(() => hrLegalApi.downloadPack(p.agent_id, "docx"))} disabled={!p.version}>Word</Btn>
            <Btn onClick={() => act(() => hrLegalApi.downloadPack(p.agent_id, "pdf"))} disabled={!p.version}>PDF</Btn>
            <Btn onClick={() => act(() => hrLegalApi.signPack(p.agent_id))} disabled={!p.version}>Firma de Legal</Btn>
            <Btn kind="ok" disabled={!p.version} onClick={() => act(() => hrLegalApi.deliverPack(p.agent_id, "Comité de empresa", today, ""))}>Marcar como entregado</Btn>
          </div>
        );
      })}
    </div>
  );
}

function Payroll() {
  const { data, err, reload } = useLoad(() => hrLegalApi.payrollReviews());
  const [period, setPeriod] = useState("");
  const [country, setCountry] = useState("MX");
  const [file, setFile] = useState<File | null>(null);
  const [e2, setE2] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (!file) return;
    setBusy(true);
    try { setE2(null); await hrLegalApi.runPayroll(period, country, file); setFile(null); await reload(); } catch (e) { setE2(e); } finally { setBusy(false); }
  };
  const resolve = async (r: PayReview, idx: number) => {
    const note = window.prompt("¿Cómo lo confirmaste?") ?? "";
    if (!note) return;
    try { setE2(null); await hrLegalApi.resolveFinding(r.id, idx, note); await reload(); } catch (e) { setE2(e); }
  };
  return (
    <div className="space-y-4">
      <p className="text-xs text-ink2">Revisión previa del archivo de nómina: marca lo que no cuadra frente al periodo anterior y a las reglas. No calcula nómina ni escribe en el archivo, y el resultado lo ve solo quien lleva la nómina.</p>
      <div className="flex flex-wrap gap-2 rounded-[10px] border border-line bg-panel p-3">
        <input className={inputCls} placeholder="Periodo, por ejemplo 2026-12" value={period} onChange={(e) => setPeriod(e.target.value)} aria-label="Periodo" />
        <select className={inputCls} value={country} onChange={(e) => setCountry(e.target.value)} aria-label="País"><option value="MX">México</option><option value="ES">España</option></select>
        <input type="file" accept=".xlsx,.csv,.xml" onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-label="Archivo de nómina" className="text-xs" />
        <Btn kind="primary" onClick={run} disabled={!file || !period || busy}>Revisar archivo</Btn>
      </div>
      <ErrorNote err={e2} />
      {err ? <Denied err={err} /> : !data ? <Loading /> : data.reviews.map((r: PayReview) => (
        <div key={r.id} className="rounded-[10px] border border-line bg-panel p-3" data-testid={`hr-review-${r.id}`}>
          <div className="text-sm font-medium text-ink">Periodo {r.period} · {r.employees} empleados</div>
          <div className="text-xs text-ink2">{findingSummary(r)}{r.compared_with ? ` Comparado con ${r.compared_with}.` : ""}</div>
          {r.notes.map((n) => <div key={n} className="text-xs text-mute">{n}</div>)}
          <ul className="mt-2 space-y-1">
            {orderFindings(r.findings).map((f) => {
              const idx = r.findings.indexOf(f);
              return (
                <li key={`${f.code}-${f.employee}-${idx}`} className={`flex flex-wrap items-center gap-2 text-[13px] ${f.resolved ? "text-mute line-through" : ""}`}>
                  <span className={f.severity === "alert" ? "text-err" : f.severity === "warning" ? "text-warn" : "text-mute"}>{FINDING_TITLE[f.code] ?? f.code}</span>
                  <span className="font-mono text-xs">{f.employee}</span><span className="flex-1 text-ink2">{f.message}</span>
                  {!f.resolved && <Btn onClick={() => resolve(r, idx)}>{f.needs_other ? "Confirmar (otra persona)" : "Marcar como revisado"}</Btn>}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

function Cases() {
  const { data, err, reload } = useLoad(() => hrLegalApi.cases());
  const [f, setF] = useState({ type: "investigation", title: "", reason: "", members: "" });
  const [e2, setE2] = useState<unknown>(null);
  const open = async () => {
    try { setE2(null); await hrLegalApi.openCase(f.type, f.title, f.reason, f.members.split(",").map((m) => m.trim()).filter(Boolean)); setF({ ...f, title: "", reason: "" }); await reload(); } catch (e) { setE2(e); }
  };
  return (
    <div className="space-y-4">
      <p className="text-xs text-ink2">Un caso es un círculo cerrado de personas con nombre: nadie más lo ve, ni el líder del departamento, ni TI, ni la dirección. Cada lectura queda registrada y se conserva por defecto. Las denuncias van por el canal de la empresa, no por aquí.</p>
      {err ? <Denied err={err} /> : !data ? <Loading /> : (
        <>
          {data.can_open && (
            <div className="flex flex-wrap gap-2 rounded-[10px] border border-line bg-panel p-3">
              <select className={inputCls} value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })} aria-label="Tipo de caso">{Object.entries(CASE_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              <input className={inputCls} placeholder="Título" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} aria-label="Título del caso" />
              <input className={`${inputCls} min-w-64 flex-1`} placeholder="Motivo (por escrito)" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} aria-label="Motivo" />
              <input className={inputCls} placeholder="Personas del círculo (ids, separados por coma)" value={f.members} onChange={(e) => setF({ ...f, members: e.target.value })} aria-label="Círculo" />
              <Btn kind="primary" onClick={open} disabled={!f.title || f.reason.length < 10}>Abrir caso</Btn>
            </div>
          )}
          <ErrorNote err={e2} />
          {data.cases.length === 0 ? <p className="text-sm text-mute">No perteneces a ningún caso.</p> : data.cases.map((c: CaseRow) => (
            <div key={c.id} className="rounded-[10px] border border-line bg-panel p-3 text-sm" data-testid={`hr-case-${c.id}`}>
              <span className="font-medium text-ink">{c.title}</span> <span className="text-xs text-mute">{CASE_TYPES[c.type] ?? c.type} · {c.status === "open" ? "abierto" : "cerrado"}{c.legal_hold ? " · conservación legal" : ""}</span>
            </div>
          ))}
        </>
      )}
    </div>
  );
}

function Signing() {
  const { data, err, reload } = useLoad(() => hrLegalApi.envelopes());
  const [e2, setE2] = useState<unknown>(null);
  const act = async (fn: () => Promise<unknown>) => { try { setE2(null); await fn(); await reload(); } catch (e) { setE2(e); } };
  return (
    <div className="space-y-3">
      <p className="text-xs text-ink2">Preparamos el sobre y comprobamos que quien firma por la empresa tiene poder para este tipo e importe de documento. No firmamos por nadie: otra persona aprueba el envío y, al firmarse, guardamos el PDF con su certificado.</p>
      <ErrorNote err={e2} />
      {err ? <Denied err={err} /> : !data ? <Loading /> : data.envelopes.length === 0 ? <p className="text-sm text-mute">No hay firmas en curso.</p> : data.envelopes.map((e: Envelope) => (
        <div key={e.id} className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-panel p-3" data-testid={`hr-envelope-${e.id}`}>
          <div className="min-w-48 flex-1"><div className="text-sm font-medium text-ink">{e.title}</div><div className="text-xs text-ink2">{envelopeText(e)}{e.signed_path ? ` · ${e.signed_path}` : ""}</div></div>
          {(e.status === "draft" || e.status === "failed") && <Btn kind="ok" onClick={() => act(() => hrLegalApi.approveEnvelope(e.id))}>Aprobar y enviar</Btn>}
          {e.status === "sent" && <Btn onClick={() => act(() => hrLegalApi.refreshEnvelope(e.id))}>Consultar estado</Btn>}
        </div>
      ))}
    </div>
  );
}

/** «Jurídico y RR. HH.»: contract calendar, transparency pack, payroll pre-review, confidential cases and e-signature. */
export function HrLegalPanel() {
  const [tab, setTab] = useState<Tab>("contratos");
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4" data-testid="hr-legal">
      <h1 className="text-lg font-semibold text-ink">Jurídico y RR. HH.</h1>
      <div role="tablist" className="flex flex-wrap gap-1 border-b border-line">
        {TABS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={`min-h-10 px-3 text-sm ${tab === k ? "border-b-2 border-accent font-medium text-accent" : "text-ink2 hover:text-ink"}`}>{label}</button>
        ))}
      </div>
      {tab === "contratos" && <Contracts />}
      {tab === "transparencia" && <Transparency />}
      {tab === "nomina" && <Payroll />}
      {tab === "casos" && <Cases />}
      {tab === "firma" && <Signing />}
    </div>
  );
}
