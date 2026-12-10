"use client";
import { useCallback, useEffect, useState } from "react";
import { useT, fmtDateTime } from "@/lib/i18n";
import { observabilityApi, type SloPanelData, type SloRow } from "@/lib/observabilityApi";
import { budgetPct, errorCategoryKey, fmtMs, parseTargetPct, pct, sloStatusKey, sloTone, sortRows, topErrors, usd } from "@/lib/observabilityLogic";
import { statusOf } from "@/lib/permissionsApi";
import { Btn, Card, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";
import { inputCls } from "../org/shared";

const TONE = { good: "bg-ok/10 text-ok", warn: "bg-warn/10 text-warn", bad: "bg-err/10 text-err", neutral: "bg-panel2 text-mute" } as const;

function Badge({ status }: { status: string }) {
  const { t } = useT();
  return <span className={`rounded-full px-2 py-0.5 text-[11.5px] font-medium ${TONE[sloTone(status)]}`}>{t(sloStatusKey(status))}</span>;
}

/** «Servicio» of Dirección (administration of the platform): how well each department and agent is doing against the
 *  objectives set here, the error budget, and the alerts. Contract: backend/internal/api/observability.go. */
export function SloPanel() {
  const { t } = useT();
  const [data, setData] = useState<SloPanelData | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [edit, setEdit] = useState<SloRow | null>(null);
  const [pctIn, setPctIn] = useState("99");
  const [p95In, setP95In] = useState("");
  const [saveErr, setSaveErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { setData(await observabilityApi.slo()); setErr(null); } catch (e) { setErr(e); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  if (err != null) {
    const denied = statusOf(err) === 403;
    return <div className="mx-auto max-w-5xl px-4 py-4 sm:px-6">{denied ? <p className="text-[13px] text-ink2" data-testid="slo-denied">{t("obs.denied")}</p> : <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "obs.err.load" }} />}</div>;
  }
  if (!data) return <div className="mx-auto max-w-5xl px-4 py-4 sm:px-6"><Loading rows={4} /></div>;

  const rep = data.report;
  const key = (r: SloRow) => `${r.scope}:${r.id}`;
  const start = (r: SloRow) => { setEdit(r); setPctIn(String(r.target?.success_pct ?? 99)); setP95In(r.target?.p95_ms ? String(r.target.p95_ms) : ""); setSaveErr(""); };
  const save = async () => {
    if (!edit) return;
    const p = parseTargetPct(pctIn);
    const ms = p95In.trim() === "" ? 0 : Number(p95In);
    if (p == null || !Number.isFinite(ms) || ms < 0) { setSaveErr("obs.target.invalid"); return; }
    setBusy(true); setSaveErr("");
    try {
      await observabilityApi.setTarget({ scope: edit.scope, scope_id: edit.scope === "org" ? "" : edit.id, success_pct: p, p95_ms: Math.round(ms), window_days: edit.target?.window_days || 28 });
      setEdit(null); await load();
    } catch { setSaveErr("obs.target.error"); } finally { setBusy(false); }
  };
  const clear = async (r: SloRow) => {
    setBusy(true);
    try { await observabilityApi.removeTarget(r.scope, r.scope === "org" ? "" : r.id); setEdit(null); await load(); } catch { setSaveErr("obs.target.error"); } finally { setBusy(false); }
  };

  const Table = ({ title, rows }: { title: string; rows: SloRow[] }) => (
    <Card title={title}>
      {rows.length === 0 ? <p className="text-[13px] text-mute">{t("obs.empty")}</p> : (
        <ul className="divide-y divide-line" data-testid="slo-rows">
          {sortRows(rows).map((r) => (
            <li key={key(r)} className="py-2.5">
              <button type="button" onClick={() => setOpen(open === key(r) ? null : key(r))} aria-expanded={open === key(r)} className="flex min-h-10 w-full flex-wrap items-center gap-x-3 gap-y-1 text-left">
                <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium text-ink">{r.name || t("obs.general")}</span>
                <Badge status={r.status} />
                <span className="text-[12.5px] text-ink2">{r.tasks > 0 ? pct(r.success_rate) : "-"}</span>
                <span className="w-24 text-right text-[12.5px] text-mute">{t("obs.budget.short", { n: budgetPct(r.budget_consumed) })}</span>
              </button>
              {open === key(r) && (
                <div className="mt-2 grid gap-3 rounded-[10px] bg-panel2 p-3 text-[12.5px] text-ink2 sm:grid-cols-2" data-testid="slo-detail">
                  <dl className="grid grid-cols-2 gap-y-1">
                    <dt>{t("obs.tasks")}</dt><dd>{r.tasks} ({t("obs.failed", { n: r.failed })})</dd>
                    <dt>{t("obs.latency")}</dt><dd>{fmtMs(r.p50_ms)} / {fmtMs(r.p95_ms)}</dd>
                    <dt>{t("obs.cost.task")}</dt><dd>{usd(r.cost_per_task_usd)}</dd>
                    <dt>{t("obs.approval.wait")}</dt><dd>{r.approvals > 0 ? `${fmtMs(r.approval_wait_p50_ms)} / ${fmtMs(r.approval_wait_p95_ms)}` : "-"}</dd>
                    <dt>{t("obs.target")}</dt><dd>{r.target ? `${r.target.success_pct} %${r.target.p95_ms ? ` · ${fmtMs(r.target.p95_ms)}` : ""}${r.inherited ? ` (${t("obs.inherited")})` : ""}` : t("obs.status.no_target")}</dd>
                  </dl>
                  <div>
                    <p className="mb-1 font-medium text-ink">{t("obs.errors")}</p>
                    {topErrors(r.errors).length === 0 ? <p className="text-mute">{t("obs.errors.none")}</p> : (
                      <ul>{topErrors(r.errors).map((e) => <li key={e.category}>{t(errorCategoryKey(e.category))}: {e.count}</li>)}</ul>
                    )}
                    {data.can_edit && <div className="mt-2"><Btn onClick={() => start(r)} data-testid="slo-edit">{t("obs.target.set")}</Btn></div>}
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );

  return (
    <div className="mx-auto grid max-w-5xl gap-4 px-4 py-4 sm:px-6" data-testid="slo-panel">
      <p className="text-[13px] text-ink2">{t("obs.intro", { n: rep.window_days })}</p>
      {rep.alerts.length > 0 && (
        <Card title={t("obs.alerts")}>
          <ul className="space-y-1.5" data-testid="slo-alerts">
            {rep.alerts.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-2 text-[13px]">
                <span className="rounded-full bg-err/10 px-2 py-0.5 text-[11.5px] font-medium text-err">{t(a.kind === "latency" ? "obs.alert.latency" : "obs.alert.budget")}</span>
                <span className="font-medium text-ink">{a.name || a.scope_id || t("obs.general")}</span>
                <span className="text-mute">{fmtDateTime(a.opened_at)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card title={t("obs.org")}>
        <div className="flex flex-wrap items-center gap-3" data-testid="slo-org">
          <Badge status={rep.org.status} />
          <span className="text-[13px] text-ink2">{rep.org.tasks > 0 ? t("obs.org.line", { rate: pct(rep.org.success_rate), tasks: rep.org.tasks }) : t("obs.status.no_data")}</span>
          {data.can_edit && <Btn onClick={() => start(rep.org)}>{t("obs.target.set")}</Btn>}
        </div>
      </Card>
      {edit && (
        <Card title={t("obs.target.title", { name: edit.name || t("obs.general") })}>
          <div className="grid gap-3 sm:grid-cols-2" data-testid="slo-form">
            <label className="grid gap-1 text-[12.5px] text-ink2">{t("obs.target.success")}
              <input className={inputCls} inputMode="decimal" value={pctIn} onChange={(e) => setPctIn(e.target.value)} data-testid="slo-pct" /></label>
            <label className="grid gap-1 text-[12.5px] text-ink2">{t("obs.target.p95")}
              <input className={inputCls} inputMode="numeric" value={p95In} onChange={(e) => setP95In(e.target.value)} placeholder={t("obs.target.p95.none")} data-testid="slo-p95" /></label>
          </div>
          {saveErr && <p role="alert" className="mt-2 text-xs text-err">{t(saveErr)}</p>}
          <div className="mt-3 flex flex-wrap gap-2">
            <Btn kind="primary" disabled={busy} onClick={() => void save()} data-testid="slo-save">{t("obs.target.save")}</Btn>
            {edit.target && !edit.inherited && <Btn kind="danger" disabled={busy} onClick={() => void clear(edit)}>{t("obs.target.remove")}</Btn>}
            <Btn onClick={() => setEdit(null)}>{t("common.close")}</Btn>
          </div>
        </Card>
      )}
      <Table title={t("obs.departments")} rows={rep.departments} />
      <Table title={t("obs.agents")} rows={rep.agents} />
    </div>
  );
}
