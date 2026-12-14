"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { chargebackApi } from "@/lib/chargebackApi";
import {
  RULES, codeError, errorKey, kindKey, linesOf, periodEnded, periodLabel, periodOptions, reasonOk, treeRows,
  type CbDept, type CbLogEntry, type CbView, type SharedRule,
} from "@/lib/chargebackLogic";
import { money } from "@/lib/contractLogic";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

/**
 * Imputación: the consumption of each department and cost centre in the month, in the contract's currency (never the model's
 * cost). Finanzas and the business direction see everything; a leader sees the line of their department, read only. The server
 * decides who may do what (GET /chargeback/report says it); this only presents it.
 */
export function ChargebackPanel() {
  const { t, locale } = useT();
  const options = useMemo(() => periodOptions(new Date()), []);
  const [period, setPeriod] = useState(options[1] ?? options[0]);
  const [view, setView] = useState<CbView | null>(null);
  const [log, setLog] = useState<CbLogEntry[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [reopening, setReopening] = useState(false);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);

  const load = useCallback(async () => {
    const mine = ++seq.current;
    try {
      const v = await chargebackApi.report(period);
      if (mine !== seq.current) return;
      setView(v); setErr(null);
      if (v.scope === "all") { const h = await chargebackApi.history(); if (mine === seq.current) setLog(h.log); }
    } catch (e) { if (mine === seq.current) { setView(null); setErr(e); } }
  }, [period]);
  useEffect(() => { void load(); }, [load]);

  const act = async (fn: () => Promise<void>, ok: string) => {
    setBusy(true); setMsg(""); setErr(null);
    try { await fn(); setMsg(ok); await load(); }
    catch (e) { const k = e instanceof ApiError ? errorKey(e.code) : undefined; if (k) setMsg(t(k)); else setErr(e); }
    finally { setBusy(false); }
  };

  const r = view?.report;
  const rows = useMemo(() => treeRows(r?.departments ?? []), [r]);
  const m = (n: number) => money(n, r?.currency ?? "USD", locale);
  const closed = r?.status === "closed";

  return (
    <div data-testid="chargeback-panel" className="mx-auto max-w-5xl space-y-4 px-4 py-4 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-ink">{t("chargeback.title")} <ConceptHelp id="chargeback" className="ml-1.5" /></h2>
          <p className="mt-1 max-w-2xl text-[12.5px] text-mute">{view?.scope === "branch" ? t("chargeback.subtitle.lead") : t("chargeback.subtitle")}</p>
        </div>
        <label className="text-[12.5px] text-ink2">
          <span className="mr-2">{t("chargeback.period")}</span>
          <select data-testid="chargeback-period" value={period} onChange={(e) => { setPeriod(e.target.value); setMsg(""); setReopening(false); setOpen(null); }}
            className="min-h-9 rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink">
            {options.map((p) => <option key={p} value={p}>{periodLabel(p, locale)}</option>)}
          </select>
        </label>
      </div>

      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "chargeback.err.load" }} />}
      {msg && <p role="status" data-testid="chargeback-msg" className="rounded-[10px] border border-line bg-panel px-3 py-2 text-[12.5px] text-ink2">{msg}</p>}
      {!view && err == null && <Loading rows={4} />}

      {r && view && (
        <>
          <section className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-xl border border-line bg-panel p-4">
              <div className="text-[12px] text-mute">{t("chargeback.total")}</div>
              <div data-testid="chargeback-total" className="mt-1 font-mono text-[20px] text-ink">{m(r.total)}</div>
              <div className={`mt-1 text-[12px] ${closed ? "font-medium text-ok" : "text-mute"}`}>
                {closed ? t("chargeback.closed", { by: r.closed_by ?? "", day: r.closed_at ? new Date(r.closed_at).toLocaleDateString(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-CR") : "" }) : t("chargeback.open")}
              </div>
            </div>
            {view.scope === "all" && (
              <div className="rounded-xl border border-line bg-panel p-4 sm:col-span-2">
                <div className="text-[12px] text-mute">{t("chargeback.shared.title")}</div>
                <div className="mt-1 text-[13px] text-ink2">{t("chargeback.shared.pool", { n: m(r.shared_pool), left: m(r.unallocated) })}</div>
                {view.can_set_rule ? (
                  <fieldset disabled={busy || closed} className="mt-2 flex flex-wrap gap-2">
                    {RULES.map((x: SharedRule) => (
                      <label key={x} className={`flex min-h-9 cursor-pointer items-center gap-2 rounded-[10px] border px-3 text-[12.5px] ${r.rule === x ? "border-accent text-accent" : "border-line text-ink2"}`}>
                        <input type="radio" name="cb-rule" checked={r.rule === x} onChange={() => void act(() => chargebackApi.setRule(x), t("chargeback.rule.saved"))} />
                        {t(`chargeback.rule.${x}`)}
                      </label>
                    ))}
                  </fieldset>
                ) : <div className="mt-1 text-[12.5px] text-ink2">{t(`chargeback.rule.${r.rule}`)}</div>}
                {closed && view.can_set_rule && <p className="mt-1 text-[11.5px] text-mute">{t("chargeback.rule.locked")}</p>}
              </div>
            )}
          </section>

          {view.scope === "all" && r.missing > 0 && (
            <p data-testid="chargeback-missing" className="rounded-[10px] border border-warn/30 bg-warn/5 px-3 py-2 text-[12.5px] text-ink2">{t("chargeback.missing", { n: r.missing })}</p>
          )}
          {view.scope === "branch" && <p className="text-[12px] text-mute">{t("chargeback.readonly")}</p>}

          {view.scope === "all" && r.centres.length > 0 && (
            <section className="rounded-xl border border-line bg-panel p-4">
              <h3 className="text-[13.5px] font-semibold text-ink">{t("chargeback.centres.title")} <ConceptHelp id="costCenter" className="ml-1.5" /></h3>
              <table className="mt-2 w-full text-left text-[12.5px]">
                <thead className="text-mute"><tr><th className="py-1 font-medium">{t("chargeback.col.centre")}</th><th className="font-medium">{t("chargeback.col.gl")}</th><th className="text-right font-medium">{t("chargeback.col.total")}</th></tr></thead>
                <tbody>{r.centres.map((c) => (
                  <tr key={c.code} className="border-t border-line"><td className="py-1.5 font-mono">{c.code}</td><td className="font-mono text-ink2">{c.gl_account || "—"}</td><td className="text-right font-mono">{m(c.total)}</td></tr>
                ))}</tbody>
              </table>
            </section>
          )}

          <section className="overflow-x-auto rounded-xl border border-line bg-panel p-4">
            <h3 className="text-[13.5px] font-semibold text-ink">{t("chargeback.depts.title")}</h3>
            <table data-testid="chargeback-depts" className="mt-2 w-full min-w-[640px] text-left text-[12.5px]">
              <thead className="text-mute"><tr>
                <th className="py-1 font-medium">{t("chargeback.col.dept")}</th><th className="font-medium">{t("chargeback.col.centre")}</th>
                <th className="text-right font-medium">{t("chargeback.col.direct")}</th><th className="text-right font-medium">{t("chargeback.col.shared")}</th>
                <th className="text-right font-medium">{t("chargeback.col.total")}</th>
              </tr></thead>
              <tbody>
                {rows.map((d) => (
                  <Fragment key={d.id}>
                    <tr className="border-t border-line">
                      <td className="py-1.5" style={{ paddingLeft: d.depth * 14 }}>
                        <button type="button" aria-expanded={open === d.id} onClick={() => setOpen(open === d.id ? null : d.id)} className="text-left text-ink hover:text-accent">
                          {d.id === "general" ? t("offices.general") : d.name}
                        </button>
                      </td>
                      <td>{view.can_set_centres && !closed ? <CentreEdit d={d} disabled={busy} onSave={(c, g) => void act(() => chargebackApi.setCentre(d.id, c, g), t("chargeback.centre.saved"))} />
                        : <span className="font-mono">{d.centre || "—"}{d.gl_account ? <span className="text-mute"> · {d.gl_account}</span> : null}</span>}</td>
                      <td className="text-right font-mono">{m(d.direct)}</td>
                      <td className="text-right font-mono">{m(d.shared + d.late)}</td>
                      <td className="text-right font-mono font-medium">{m(d.total)}</td>
                    </tr>
                    {open === d.id && (
                      <tr className="bg-panel2"><td colSpan={5} className="px-3 py-2">
                        {linesOf(r.lines, d.id).length === 0 ? <span className="text-mute">{t("chargeback.lines.none")}</span> : (
                          <ul className="space-y-0.5">{linesOf(r.lines, d.id).map((l, i) => (
                            <li key={i} className="flex justify-between gap-3"><span>{l.agent_name ? `${l.agent_name} · ` : ""}<span className="text-mute">{t(kindKey(l.kind))}</span></span><span className="font-mono">{m(l.amount)}</span></li>
                          ))}</ul>
                        )}
                      </td></tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </section>

          {(view.can_close || view.can_export) && (
            <section className="flex flex-wrap items-center gap-2">
              {!closed && view.can_close && (
                <Btn kind="primary" data-testid="chargeback-close" disabled={busy || !periodEnded(period, new Date())} onClick={() => void act(() => chargebackApi.close(period), t("chargeback.close.done"))}>{t("chargeback.close")}</Btn>
              )}
              {!closed && view.can_close && !periodEnded(period, new Date()) && <span className="text-[12px] text-mute">{t("chargeback.close.notEnded")}</span>}
              {closed && view.can_close && <Btn data-testid="chargeback-reopen" disabled={busy} onClick={() => setReopening(true)}>{t("chargeback.reopen")}</Btn>}
              {closed && view.can_export && (["csv", "json"] as const).map((f) => (
                <Btn key={f} data-testid={`chargeback-export-${f}`} disabled={busy} onClick={() => void act(() => chargebackApi.export(period, f), t("chargeback.export.done"))}>{t(`chargeback.export.${f}`)}</Btn>
              ))}
            </section>
          )}

          {reopening && closed && (
            <section className="space-y-2 rounded-xl border border-line bg-panel p-4">
              <label className="block text-[12.5px] text-ink2" htmlFor="cb-reason">{t("chargeback.reopen.reason")}</label>
              <textarea id="cb-reason" data-testid="chargeback-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} rows={3}
                className="w-full rounded-[10px] border border-line bg-panel p-2 text-[13px] text-ink" />
              <div className="flex gap-2">
                <Btn kind="danger" disabled={busy || !reasonOk(reason)} onClick={() => void act(async () => { await chargebackApi.reopen(period, reason); setReason(""); setReopening(false); }, t("chargeback.reopen.done"))}>{t("chargeback.reopen.confirm")}</Btn>
                <Btn onClick={() => setReopening(false)}>{t("chargeback.cancel")}</Btn>
              </div>
            </section>
          )}

          {view.scope === "all" && log.length > 0 && (
            <section className="rounded-xl border border-line bg-panel p-4">
              <h3 className="text-[13.5px] font-semibold text-ink">{t("chargeback.history.title")}</h3>
              <ul className="mt-2 space-y-1 text-[12.5px] text-ink2">{log.map((e) => (
                <li key={e.id}>{t(`chargeback.history.${e.action}`, { period: periodLabel(e.period, locale), who: e.actor, day: new Date(e.at).toLocaleDateString(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-CR") })}{e.reason ? ` — ${e.reason}` : ""}</li>
              ))}</ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}

function CentreEdit({ d, disabled, onSave }: { d: CbDept; disabled: boolean; onSave: (code: string, gl: string) => void }) {
  const { t } = useT();
  const [code, setCode] = useState(d.centre);
  const [gl, setGl] = useState(d.gl_account);
  useEffect(() => { setCode(d.centre); setGl(d.gl_account); }, [d.centre, d.gl_account]);
  const bad = codeError(code, gl);
  const dirty = code !== d.centre || gl !== d.gl_account;
  return (
    <span className="flex flex-wrap items-center gap-1">
      <input aria-label={t("chargeback.col.centre")} value={code} onChange={(e) => setCode(e.target.value)} maxLength={32} placeholder={t("chargeback.centre.ph")}
        className={`min-h-9 w-24 rounded-md border bg-panel px-2 font-mono text-[12px] ${bad === "code" ? "border-err" : "border-line"}`} />
      <input aria-label={t("chargeback.col.gl")} value={gl} onChange={(e) => setGl(e.target.value)} maxLength={32} placeholder={t("chargeback.gl.ph")}
        className={`min-h-9 w-20 rounded-md border bg-panel px-2 font-mono text-[12px] ${bad === "gl" ? "border-err" : "border-line"}`} />
      {dirty && <Btn disabled={disabled || bad !== ""} onClick={() => onSave(code, gl)}>{t("chargeback.save")}</Btn>}
      {bad && <span className="text-[11px] text-err">{t("chargeback.centre.invalid")}</span>}
    </span>
  );
}
