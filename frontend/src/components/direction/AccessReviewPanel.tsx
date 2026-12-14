"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { accessReviewApi } from "@/lib/accessReviewApi";
import { officesApi } from "@/lib/officesApi";
import {
  EMPTY_FORM, KINDS, arErrorKey, connectorName, daysLeft, detailKey, formError, isLate, pendingSorted, percentDone, toggleKind, waitingCount,
  type ArCampaign, type ArDetail, type ArForm, type ArItem, type ArList, type ArMine,
} from "@/lib/accessReviewLogic";
import { mappableOffices } from "@/lib/directoryLogic";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

/**
 * Revisiones de acceso: each leader certifies who has access to their branch (people, agents shared, connectors); what nobody
 * certifies by the deadline is revoked or goes up, as the campaign says. Compliance opens, follows, closes and exports; the
 * business direction opens and follows; a leader answers only their own lines and never their own access. The server decides.
 */
export function AccessReviewPanel() {
  const { t } = useT();
  const [list, setList] = useState<ArList | null>(null);
  const [mine, setMine] = useState<ArMine[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);

  const load = useCallback(async () => {
    const n = ++seq.current;
    try {
      const [l, m] = await Promise.all([accessReviewApi.list(), accessReviewApi.mine()]);
      if (n !== seq.current) return;
      setList(l); setMine(m); setErr(null);
    } catch (e) { if (n === seq.current) setErr(e); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const act = async (fn: () => Promise<unknown>, ok = "") => {
    setBusy(true); setMsg(""); setErr(null);
    try { await fn(); if (ok) setMsg(ok); await load(); }
    catch (e) { const k = e instanceof ApiError ? arErrorKey(e.code) : undefined; if (k) setMsg(t(k)); else setErr(e); }
    finally { setBusy(false); }
  };

  const waiting = mine ? waitingCount(mine) : 0;

  return (
    <div data-testid="access-reviews" className="mx-auto max-w-5xl space-y-5 px-4 py-4 sm:px-6">
      <div>
        <h2 className="text-[15px] font-semibold text-ink">{t("ar.title")} <ConceptHelp id="accessReview" className="ml-1.5" /></h2>
        <p className="mt-1 max-w-2xl text-[12.5px] text-mute">{list?.can_manage ? t("ar.subtitle") : t("ar.subtitle.lead")}</p>
      </div>
      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "ar.err.load" }} />}
      {msg && <p role="status" className="rounded-[10px] border border-line bg-panel2 px-3 py-2 text-[12.5px] text-ink2">{msg}</p>}
      {!list && err == null && <Loading rows={3} />}

      {mine && mine.length > 0 && (
        <section data-testid="ar-mine" className="space-y-3">
          <h3 className="text-[13.5px] font-semibold text-ink">{t("ar.mine.title")}</h3>
          <p className="text-[12.5px] text-mute">{waiting === 0 ? t("ar.mine.none") : t(waiting === 1 ? "ar.mine.one" : "ar.mine.other", { n: waiting })}</p>
          {mine.map((m) => <MineCampaign key={m.campaign.id} m={m} busy={busy} onDecide={(it, d, c) => act(() => accessReviewApi.decide(it.id, d, c), t(d === "certify" ? "ar.done.certified" : "ar.done.revoked"))} />)}
        </section>
      )}
      {mine && mine.length === 0 && list && !list.can_manage && <p className="text-[13px] text-mute" data-testid="ar-mine-empty">{t("ar.mine.empty")}</p>}

      {list?.can_manage && (
        <Campaigns list={list} busy={busy} onStart={(f) => act(() => accessReviewApi.start(f), t("ar.started"))}
          onClose={(c) => act(() => accessReviewApi.close(c.id), t("ar.closedMsg"))} onExport={(id, fmt) => act(() => (fmt === "csv" ? accessReviewApi.exportCsv(id) : accessReviewApi.exportJson(id)))} />
      )}
    </div>
  );
}

function MineCampaign({ m, busy, onDecide }: { m: ArMine; busy: boolean; onDecide: (it: ArItem, d: "certify" | "revoke", comment: string) => void }) {
  const { t, locale } = useT();
  const [now] = useState(() => Date.now());
  const items = useMemo(() => pendingSorted(m.items), [m.items]);
  const [comments, setComments] = useState<Record<string, string>>({});
  const lineDetail = (it: ArItem) => { const k = detailKey(it.kind, it.detail); return k ? t(k) : connectorName(it.detail); };
  const date = (iso: string) => new Intl.DateTimeFormat(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-CR", { dateStyle: "medium", timeZone: "UTC" }).format(new Date(iso));
  if (items.length === 0) return null;
  return (
    <div className="rounded-xl border border-line bg-panel">
      <div className="border-b border-line px-4 py-3">
        <div className="text-[13.5px] font-medium text-ink">{m.campaign.name}</div>
        <div className="text-[12px] text-mute">{t("ar.deadline", { date: date(m.campaign.deadline) })} · {m.campaign.scope_label || t("ar.scope.all")}</div>
      </div>
      <ul className="divide-y divide-line">
        {items.map((it) => (
          <li key={it.id} data-testid="ar-line" className="space-y-2 px-4 py-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div className="text-[13.5px] text-ink">
                <span className="font-medium">{it.subject_label}</span>
                {it.agent_label && <span className="text-ink2"> · {it.agent_label}</span>}
                <span className="ml-2 rounded-md border border-line px-1.5 py-0.5 text-[11px] text-ink2">{t(`ar.kind.${it.kind}`)}</span>
              </div>
              <div className={`text-[12px] ${isLate(it, now) ? "text-err" : "text-mute"}`}>
                {isLate(it, now) ? t("ar.late") : t("ar.daysLeft", { n: Math.max(0, daysLeft(it.due_at, now)) })}
              </div>
            </div>
            <div className="text-[12.5px] text-mute">{[it.office_label, lineDetail(it)].filter(Boolean).join(" · ")}</div>
            <div className="flex flex-wrap items-center gap-2">
              <input aria-label={t("ar.comment")} placeholder={t("ar.comment")} maxLength={500} value={comments[it.id] ?? ""} onChange={(e) => setComments({ ...comments, [it.id]: e.target.value })}
                className="min-h-9 min-w-0 flex-1 rounded-[10px] border border-line bg-panel px-2.5 text-[13px] text-ink" />
              <Btn kind="ok" disabled={busy} data-testid="ar-certify" onClick={() => onDecide(it, "certify", comments[it.id] ?? "")}>{t("ar.certify")}</Btn>
              <Btn kind="danger" disabled={busy} data-testid="ar-revoke" onClick={() => { if (window.confirm(t("ar.revoke.confirm", { who: it.subject_label }))) onDecide(it, "revoke", comments[it.id] ?? ""); }}>{t("ar.revoke")}</Btn>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Campaigns({ list, busy, onStart, onClose, onExport }: { list: ArList; busy: boolean; onStart: (f: ArForm) => void; onClose: (c: ArCampaign) => void; onExport: (id: string, fmt: "csv" | "json") => void }) {
  const { t } = useT();
  const [open, setOpen] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  return (
    <section data-testid="ar-campaigns" className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-[13.5px] font-semibold text-ink">{t("ar.campaigns.title")}</h3>
        <Btn kind="primary" data-testid="ar-new" onClick={() => setCreating((v) => !v)}>{t("ar.new")}</Btn>
      </div>
      {creating && <NewCampaign busy={busy} onCancel={() => setCreating(false)} onCreate={(f) => { onStart(f); setCreating(false); }} />}
      {list.campaigns.length === 0 && <p className="text-[13px] text-mute">{t("ar.campaigns.empty")}</p>}
      <ul className="space-y-2">
        {list.campaigns.map((c) => {
          const d = c as Partial<ArDetail> & ArCampaign;
          const hasProgress = typeof d.total === "number";
          return (
            <li key={c.id} data-testid="ar-campaign" className="rounded-xl border border-line bg-panel">
              <button type="button" onClick={() => setOpen(open === c.id ? null : c.id)} aria-expanded={open === c.id} className="flex min-h-11 w-full flex-wrap items-center justify-between gap-2 px-4 py-3 text-left">
                <span className="text-[13.5px] font-medium text-ink">{c.name}</span>
                <span className="flex items-center gap-3 text-[12px] text-mute">
                  <span>{c.scope_label || t("ar.scope.all")}</span>
                  <span className={c.status === "open" ? "text-accent" : "text-mute"}>{t(c.status === "open" ? "ar.open" : "ar.closed")}</span>
                  {hasProgress && <span>{t("ar.progress", { pct: percentDone({ total: d.total ?? 0, pending: d.pending ?? 0 }), n: d.pending ?? 0 })}</span>}
                </span>
              </button>
              {hasProgress && <div className="mx-4 mb-3 h-1.5 overflow-hidden rounded-full bg-panel2" aria-hidden><div className="h-full bg-accent" style={{ width: `${percentDone({ total: d.total ?? 0, pending: d.pending ?? 0 })}%` }} /></div>}
              {open === c.id && (
                <div className="space-y-3 border-t border-line px-4 py-3">
                  {hasProgress && (
                    <dl className="grid grid-cols-2 gap-2 text-[12.5px] sm:grid-cols-5">
                      {(["certified", "revoked", "expired", "pending", "overdue"] as const).map((k) => (
                        <div key={k}><dt className="text-mute">{t(`ar.stat.${k}`)}</dt><dd className="text-[15px] font-semibold text-ink">{d[k] ?? 0}</dd></div>
                      ))}
                    </dl>
                  )}
                  {d.reviewers && d.reviewers.length > 0 && (
                    <div>
                      <div className="mb-1 text-[12px] font-medium text-ink2">{t("ar.reviewers")}</div>
                      <ul className="space-y-1 text-[12.5px] text-ink2">
                        {d.reviewers.map((r) => <li key={r.reviewer_id} className="flex justify-between gap-3"><span>{r.name || "—"}</span><span className="text-mute">{t("ar.progress", { pct: percentDone(r), n: r.pending })}</span></li>)}
                      </ul>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {list.can_export && <Btn disabled={busy} data-testid="ar-export-csv" onClick={() => onExport(c.id, "csv")}>{t("ar.export.csv")}</Btn>}
                    {list.can_export && <Btn disabled={busy} data-testid="ar-export-json" onClick={() => onExport(c.id, "json")}>{t("ar.export.json")}</Btn>}
                    {list.can_export && c.status === "open" && <Btn kind="danger" disabled={busy} data-testid="ar-close" onClick={() => { if (window.confirm(t("ar.close.confirm"))) onClose(c); }}>{t("ar.close")}</Btn>}
                  </div>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function NewCampaign({ busy, onCreate, onCancel }: { busy: boolean; onCreate: (f: ArForm) => void; onCancel: () => void }) {
  const { t } = useT();
  const [f, setF] = useState<ArForm>(EMPTY_FORM);
  const [offices, setOffices] = useState<{ id: string; name: string }[]>([]);
  const [showErr, setShowErr] = useState(false);
  useEffect(() => { officesApi.list().then((r) => setOffices(mappableOffices(r.offices))).catch(() => setOffices([])); }, []);
  const today = new Date().toISOString().slice(0, 10);
  const problem = formError(f, today);
  const field = "min-h-9 w-full rounded-[10px] border border-line bg-panel px-2.5 text-[13px] text-ink";
  return (
    <form data-testid="ar-form" className="space-y-3 rounded-xl border border-line bg-panel p-4" onSubmit={(e) => { e.preventDefault(); if (problem) setShowErr(true); else onCreate(f); }}>
      <label className="block text-[12.5px] text-ink2">{t("ar.form.name")}
        <input data-testid="ar-form-name" className={`${field} mt-1`} maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
      </label>
      <label className="block text-[12.5px] text-ink2">{t("ar.form.scope")}
        <select className={`${field} mt-1`} value={f.scope_office} onChange={(e) => setF({ ...f, scope_office: e.target.value })}>
          <option value="">{t("ar.scope.all")}</option>
          {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
      </label>
      <fieldset className="text-[12.5px] text-ink2">
        <legend className="mb-1">{t("ar.form.kinds")}</legend>
        <div className="flex flex-wrap gap-4">
          {KINDS.map((k) => (
            <label key={k} className="flex items-center gap-2 text-ink"><input type="checkbox" className="h-4 w-4 accent-[var(--accent,#0A66C2)]" checked={f.kinds.includes(k)} onChange={() => setF({ ...f, kinds: toggleKind(f.kinds, k) })} />{t(`ar.kind.${k}`)}</label>
          ))}
        </div>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block text-[12.5px] text-ink2">{t("ar.form.deadline")}
          <input data-testid="ar-form-deadline" type="date" min={today} className={`${field} mt-1`} value={f.deadline} onChange={(e) => setF({ ...f, deadline: e.target.value })} />
        </label>
        <label className="block text-[12.5px] text-ink2">{t("ar.form.onExpire")}
          <select className={`${field} mt-1`} value={f.on_expire} onChange={(e) => setF({ ...f, on_expire: e.target.value as ArForm["on_expire"] })}>
            <option value="escalate">{t("ar.form.onExpire.escalate")}</option>
            <option value="revoke">{t("ar.form.onExpire.revoke")}</option>
          </select>
        </label>
        <label className="block text-[12.5px] text-ink2">{t("ar.form.escalation")}
          <input type="number" min={0} max={90} className={`${field} mt-1`} value={f.escalation_days} onChange={(e) => setF({ ...f, escalation_days: e.target.value })} />
        </label>
        <label className="block text-[12.5px] text-ink2">{t("ar.form.repeat")}
          <input type="number" min={0} max={366} className={`${field} mt-1`} value={f.repeat_days} onChange={(e) => setF({ ...f, repeat_days: e.target.value })} />
        </label>
      </div>
      {showErr && problem && <p role="alert" className="text-[12.5px] text-err">{t(`ar.form.err.${problem}`)}</p>}
      <div className="flex gap-2">
        <Btn kind="primary" type="submit" disabled={busy} data-testid="ar-form-submit">{t("ar.form.create")}</Btn>
        <Btn onClick={onCancel}>{t("ar.form.cancel")}</Btn>
      </div>
    </form>
  );
}
