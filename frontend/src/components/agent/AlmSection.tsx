"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { almApi, type AgentEvals, type Environments } from "@/lib/almApi";
import { actions, canRollback, errorKey, lastRunBySet, overrideValid, rollbackTargets, stage } from "@/lib/almLogic";
import { Btn, Card } from "../ui";

/** "Entornos y evaluaciones" of one agent: borrador -> prueba -> producción, the evaluations that production requires and
 *  the pending approval. The server decides (who may, what is missing); the screen explains it in plain words. */
export function AlmSection({ id }: { id: string }) {
  const { t } = useT();
  const [env, setEnv] = useState<Environments | null>(null);
  const [ev, setEv] = useState<AgentEvals | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");

  const load = useCallback(async () => {
    try {
      const [e, v] = await Promise.all([almApi.environments(id), almApi.evals(id)]);
      setEnv(e); setEv(v); setErr("");
    } catch (e) { setErr(e instanceof ApiError && e.status === 404 ? "" : "alm.err.load"); }
  }, [id]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { // a running evaluation finishes by itself: look again until it does
    if (!ev?.running) return;
    const h = setInterval(() => { void load(); }, 4000);
    return () => clearInterval(h);
  }, [ev?.running, load]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr("");
    try { await fn(); setReason(""); await load(); } catch (e) {
      const api = e instanceof ApiError ? e : null;
      setErr(errorKey(api?.code, api?.status));
      await load();
    } finally { setBusy(false); }
  };

  if (!env || !ev) return err ? <Card title={t("alm.title")}><p className="text-xs text-err">{t(err)}</p></Card> : null;
  const a = actions(env);
  const st = stage(env);
  const last = lastRunBySet(ev.runs);
  const gate = env.pending?.gate ?? env.gate;
  const back = rollbackTargets(env);
  const mayBack = canRollback(env);
  const pointer = (k: "draft" | "test" | "production") => (k === "draft" ? env.draft : env[k]);

  return (
    <Card title={t("alm.title")} help="environments">
      <div data-testid="agent-alm" className="space-y-3">
        <p className="text-xs text-ink2">{t("alm.intro")}</p>
        <p className="text-xs text-ink2">{t("alm.pinNote")}</p>
        {err && <p role="alert" className="text-xs text-err">{t(err)}</p>}
        <ol className="grid grid-cols-3 gap-2 text-xs">
          {(["draft", "test", "production"] as const).map((k) => (
            <li key={k} className={`rounded-md border px-2.5 py-2 ${st === k ? "border-accent bg-accent-soft" : "border-line"}`}>
              <div className="font-medium text-ink">{t(`alm.env.${k}`)}</div>
              <div className="text-ink2">{pointer(k) ? t("alm.version", { n: pointer(k)!.version }) : t("alm.none")}</div>
            </li>
          ))}
        </ol>
        {env.drift && env.production && <p className="text-xs text-ink2">{t("alm.drift")}</p>}
        {ev.sets.length > 0 && (
          <ul className="space-y-1.5" data-testid="alm-sets">
            {ev.sets.map((s) => {
              const r = last[s.id];
              return (
                <li key={s.id} className="flex items-center justify-between gap-2 text-xs">
                  <span className="text-ink">{s.name} <span className="text-ink2">({t("alm.cases", { n: s.case_count })})</span></span>
                  <span className="flex items-center gap-2">
                    {r && <span className="text-ink2">{r.status === "done" ? t("alm.score", { n: r.score, v: r.version }) : t("alm.notEvidence", { v: r.version })}</span>}
                    {env.can_request && <Btn disabled={busy || ev.running} onClick={() => void act(() => almApi.run(id, s.id))}>{t("alm.evaluate")}</Btn>}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        {ev.running && <p className="text-xs text-ink2">{t("alm.running")}</p>}
        {!gate.passed && (st === "test" || env.pending) && gate.explanation && <p className="text-xs text-warn" data-testid="alm-gate">{gate.explanation}</p>}
        {env.pending && <p className="text-xs text-ink" data-testid="alm-pending">{t(`alm.pending.${env.pending.kind}`, { n: env.pending.version })}</p>}
        {back.length > 0 && (
          <div className="space-y-1.5" data-testid="alm-rollback">
            <div className="text-xs font-medium text-ink">{t("alm.rollback.title")}</div>
            <p className="text-xs text-ink2">{t("alm.rollback.help")}</p>
            {!mayBack && <p className="text-xs text-ink2">{t("alm.rollback.disabled")}</p>}
            <ul className="space-y-1">
              {back.map((v) => (
                <li key={v} className="flex items-center justify-between gap-2 text-xs">
                  <span className="text-ink">{t("alm.version", { n: v })}</span>
                  <Btn disabled={busy || !mayBack} data-testid={`alm-rollback-${v}`}
                    onClick={() => { if (window.confirm(t("alm.rollback.confirm", { n: v }))) void act(() => almApi.rollback(id, v)); }}>
                    {t("alm.rollback.btn")}
                  </Btn>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          {a.toTest && <Btn kind="primary" disabled={busy} onClick={() => void act(() => almApi.toTest(id))}>{t("alm.toTest")}</Btn>}
          {a.toProduction && <Btn kind="primary" disabled={busy} onClick={() => void act(() => almApi.toProduction(id))}>{t("alm.toProduction")}</Btn>}
          {a.approve && <Btn kind="ok" disabled={busy} onClick={() => void act(() => almApi.approve(env.pending!.id, {}))}>{t("alm.approve")}</Btn>}
          {a.reject && <Btn kind="danger" disabled={busy} onClick={() => void act(() => almApi.reject(env.pending!.id))}>{t("alm.reject")}</Btn>}
          {a.cancel && <Btn disabled={busy} onClick={() => void act(() => almApi.cancel(env.pending!.id))}>{t("alm.cancel")}</Btn>}
        </div>
        {a.sole && (
          <div className="space-y-1.5 rounded-md border border-line p-2.5" data-testid="alm-sole">
            <p className="text-xs text-ink2">{t("alm.soleHelp")}</p>
            <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} className="w-full rounded-md border border-line-strong px-2 py-1 text-xs" aria-label={t("alm.overrideReason")} />
            <Btn kind="primary" disabled={busy || !overrideValid(reason)} onClick={() => void act(() => almApi.approve(env.pending!.id, { reason }))}>{t("alm.sole")}</Btn>
          </div>
        )}
        {env.history.find((h) => h.sole) && <p className="text-xs text-warn" data-testid="alm-sole-mark">{t("alm.soleMark")}</p>}
        {a.override && (
          <div className="space-y-1.5 rounded-md border border-line p-2.5">
            <p className="text-xs text-ink2">{t("alm.overrideHelp")}</p>
            <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} className="w-full rounded-md border border-line-strong px-2 py-1 text-xs" aria-label={t("alm.overrideReason")} />
            <Btn kind="danger" disabled={busy || !overrideValid(reason)} onClick={() => void act(() => almApi.approve(env.pending!.id, { override: true, reason }))}>{t("alm.override")}</Btn>
          </div>
        )}
      </div>
    </Card>
  );
}
