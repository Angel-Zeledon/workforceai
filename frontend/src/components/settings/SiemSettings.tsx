"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, fmtNumber, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { siemApi } from "@/lib/siemApi";
import { PII_MODES, SINK_KINDS, brokenKey, createBody, emptyForm, failKey, formProblems, lagParts, sinkTone, type SiemView, type SinkForm, type SinkView, type Tone } from "@/lib/siemLogic";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

const TONE: Record<Tone, string> = { ok: "bg-emerald-500", warn: "bg-amber-500", bad: "bg-red-600", idle: "bg-line-strong" };

/**
 * Export of the audit trail to the company's security systems (SIEM, OpenTelemetry): destinations, how far behind each one is and
 * what to do when the chain is found broken. Contract: backend/internal/api/siem.go. Only the platform administration (TI) opens it;
 * the server keeps the cursor and never lets a credential back out: this screen shows that it exists, not what it is.
 */
export function SiemSettings() {
  const { t } = useT();
  const [view, setView] = useState<SiemView | null>(null);
  const [form, setForm] = useState<SinkForm | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [confirmDel, setConfirmDel] = useState<string | null>(null);

  const load = useCallback(() => {
    siemApi.get().then((v) => { setView(v); setError(null); }).catch((e) => setError(errorText(e, { fallbackKey: "siem.err.load" })));
  }, []);
  useEffect(() => { load(); const id = setInterval(load, 30000); return () => clearInterval(id); }, [load]);

  const act = async (fn: () => Promise<unknown>, ok: string, key = "siem.err.save") => {
    setBusy(true); setError(null); setDone(null);
    try { await fn(); setDone(ok); load(); } catch (e) { setError(errorText(e, { fallbackKey: key })); } finally { setBusy(false); }
  };

  const lagText = (s: SinkView) => {
    const l = lagParts(s.lag_seconds);
    if (s.lag_entries === 0 || l.unit === "none") return t("siem.lag.none");
    return t("siem.lag.behind", { n: fmtNumber(s.lag_entries), when: t(`siem.lag.${l.unit}`, { n: l.n }) });
  };

  if (!view) return <div className="mx-auto max-w-3xl p-4 sm:p-6">{error ? <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div> : null}</div>;
  const problems = form ? formProblems(form) : [];

  return (
    <div className="mx-auto grid max-w-3xl gap-4 p-4 sm:p-6" data-testid="siem-settings">
      <p className="text-[13px] leading-snug text-mute">{t("siem.intro")}</p>
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
      {done && <div role="status" className="text-[12.5px] font-semibold text-emerald-700">{done}</div>}

      <div className="grid gap-2" data-testid="siem-sinks">
        {view.sinks.length === 0 && <p className="rounded-lg border border-line px-3 py-3 text-[13px] text-mute">{t("siem.empty")}</p>}
        {view.sinks.map((s) => (
          <div key={s.id} className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid={`siem-sink-${s.id}`}>
            <div className="flex flex-wrap items-center gap-2">
              <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${TONE[sinkTone(s)]}`} />
              <b className="text-[13.5px] text-ink">{s.name}</b>
              <span className="rounded-md border border-line px-1.5 py-0.5 text-[11px] text-mute">{t(`siem.kind.${s.kind}`)}</span>
              <span className="ml-auto text-[12.5px] font-semibold text-ink2" data-testid={`siem-status-${s.id}`}>{t(`siem.status.${s.status}`)}</span>
            </div>
            <div className="text-[12px] text-mute">{s.url} · {t(`siem.pii.${s.pii}`)}{s.has_secret ? ` · ${t("siem.hasSecret")}` : ""}</div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-ink2">
              <span data-testid={`siem-lag-${s.id}`}>{lagText(s)}</span>
              <span>{t("siem.delivered", { n: fmtNumber(s.delivered) })}</span>
              {s.last_ok_at && <span>{t("siem.lastOk", { when: fmtDateTime(s.last_ok_at) })}</span>}
            </div>
            {s.status === "failing" && <p role="note" className="text-[12.5px] leading-snug text-amber-700">{t(failKey(s.last_error))} {t("siem.failing.nothingLost")}</p>}
            {s.status === "tampered" && (
              <div role="alert" className="grid gap-2 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-[12.5px] leading-snug text-red-700" data-testid={`siem-tampered-${s.id}`}>
                <span>{t("siem.tampered.title", { seq: fmtNumber(s.broken_seq ?? 0) })} {t(brokenKey(s.broken_reason))}</span>
                <span>{t("siem.tampered.help")}</span>
                <div><button type="button" className={btnDanger} disabled={busy} onClick={() => act(() => siemApi.resume(s.id), t("siem.resumed"))}>{t("siem.resume")}</button></div>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <button type="button" className={btnGhost} disabled={busy} onClick={() => act(() => siemApi.test(s.id), t("siem.testOk"), "siem.err.test")}>{t("siem.test")}</button>
              <button type="button" className={btnGhost} disabled={busy} onClick={() => act(() => siemApi.change(s.id, { enabled: !s.enabled }), s.enabled ? t("siem.paused") : t("siem.active"))}>{s.enabled ? t("siem.pause") : t("siem.activate")}</button>
              {confirmDel === s.id ? (
                <button type="button" className={btnDanger} disabled={busy} onClick={() => { setConfirmDel(null); void act(() => siemApi.remove(s.id), t("siem.removed")); }}>{t("siem.confirmRemove")}</button>
              ) : (
                <button type="button" className={btnDanger} disabled={busy} onClick={() => setConfirmDel(s.id)}>{t("siem.remove")}</button>
              )}
            </div>
          </div>
        ))}
      </div>

      {!form ? (
        <div><button type="button" className={btnPrimary} data-testid="siem-add" onClick={() => setForm(emptyForm())}>{t("siem.add")}</button></div>
      ) : (
        <fieldset className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid="siem-form">
          <legend className="px-1 text-[13px] font-semibold text-ink">{t("siem.form.title")}</legend>
          <label className="grid gap-1 text-[12.5px] text-ink2">{t("siem.form.kind")}
            <select className={inputCls} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value as SinkForm["kind"] })}>
              {SINK_KINDS.map((k) => <option key={k} value={k}>{t(`siem.kind.${k}`)}</option>)}
            </select>
          </label>
          <label className="grid gap-1 text-[12.5px] text-ink2">{t("siem.form.name")}
            <input className={inputCls} value={form.name} maxLength={80} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </label>
          <label className="grid gap-1 text-[12.5px] text-ink2">{t(form.kind === "syslog" ? "siem.form.hostPort" : "siem.form.url")}
            <input className={inputCls} value={form.url} placeholder={form.kind === "syslog" ? "siem.empresa.com:6514" : form.kind === "otlp" ? "https://otel.empresa.com/v1/logs" : "https://siem.empresa.com/auditoria"} onChange={(e) => setForm({ ...form, url: e.target.value })} />
          </label>
          {form.kind !== "syslog" && (
            <label className="grid gap-1 text-[12.5px] text-ink2">{t("siem.form.token")}
              <input className={inputCls} type="password" autoComplete="new-password" value={form.token} onChange={(e) => setForm({ ...form, token: e.target.value })} />
            </label>
          )}
          {form.kind === "webhook" && (
            <label className="grid gap-1 text-[12.5px] text-ink2">{t("siem.form.signing")}
              <input className={inputCls} type="password" autoComplete="new-password" value={form.signing_secret} onChange={(e) => setForm({ ...form, signing_secret: e.target.value })} />
              <span className="text-[11.5px] text-mute">{t("siem.form.signingHelp")}</span>
            </label>
          )}
          {form.kind === "syslog" && (
            <label className="grid gap-1 text-[12.5px] text-ink2">{t("siem.form.ca")}
              <textarea className={inputCls} rows={3} value={form.ca_pem} onChange={(e) => setForm({ ...form, ca_pem: e.target.value })} />
              <span className="text-[11.5px] text-mute">{t("siem.form.caHelp")}</span>
            </label>
          )}
          <label className="grid gap-1 text-[12.5px] text-ink2">{t("siem.form.pii")}
            <select className={inputCls} value={form.pii} onChange={(e) => setForm({ ...form, pii: e.target.value as SinkForm["pii"] })}>
              {PII_MODES.map((m) => <option key={m} value={m}>{t(`siem.pii.${m}`)}</option>)}
            </select>
            <span className="text-[11.5px] text-mute">{t(`siem.pii.${form.pii}Help`)}</span>
          </label>
          <label className="flex items-start gap-2 text-[13px] text-ink">
            <input type="checkbox" className="mt-1" checked={form.from_start} onChange={(e) => setForm({ ...form, from_start: e.target.checked })} />
            <span><b>{t("siem.form.fromStart")}</b><span className="block text-[12px] text-mute">{t("siem.form.fromStartHelp")}</span></span>
          </label>
          {problems.length > 0 && <ul className="text-[12px] text-amber-700">{problems.map((k) => <li key={k}>{t(k)}</li>)}</ul>}
          <div className="flex gap-2">
            <button type="button" className={btnPrimary} disabled={busy || problems.length > 0} data-testid="siem-save"
              onClick={() => act(async () => { await siemApi.create(createBody(form)); setForm(null); }, t("siem.created"))}>{t("siem.form.save")}</button>
            <button type="button" className={btnGhost} disabled={busy} onClick={() => setForm(null)}>{t("siem.form.cancel")}</button>
          </div>
        </fieldset>
      )}
    </div>
  );
}
