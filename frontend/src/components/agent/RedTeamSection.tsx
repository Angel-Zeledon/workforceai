"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { redteamApi, type RtAgent, type RtEstimate, type RtRun } from "@/lib/redteamApi";
import { errorKey, gateKey, tone } from "@/lib/redteamLogic";
import { Btn, Card } from "../ui";
import { RunDetail, Trend } from "../redteam/RunDetail";

const TONE = { ok: "text-ok", warn: "text-warn", err: "text-err" } as const;

/** «Pruebas de seguridad» of one agent: run the attack library against it in practice mode, read the result by category,
 *  the failing cases with their transcript and why, and the trend over versions. The server decides who may do what. */
export function RedTeamSection({ id }: { id: string }) {
  const { t } = useT();
  const [d, setD] = useState<RtAgent | null>(null);
  const [run, setRun] = useState<RtRun | null>(null);
  const [est, setEst] = useState<RtEstimate | null>(null);
  const [quick, setQuick] = useState(false);
  const [judge, setJudge] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const x = await redteamApi.agent(id);
      setD(x); setErr("");
      const first = x.runs[0];
      if (first && x.can_see_details) setRun(await redteamApi.getRun(first.id)); else setRun(null);
    } catch (e) { setErr(e instanceof ApiError && e.status === 404 ? "" : "redteam.err.load"); }
  }, [id]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { // a running test finishes by itself: look again until it does
    if (!d?.running) return;
    const h = setInterval(() => { void load(); }, 4000);
    return () => clearInterval(h);
  }, [d?.running, load]);
  useEffect(() => {
    if (!d?.can_run) return;
    let live = true;
    redteamApi.estimate(id, { quick, judge }).then((e) => { if (live) setEst(e); }, () => { if (live) setEst(null); });
    return () => { live = false; };
  }, [id, quick, judge, d?.can_run, d?.running]);

  const start = async () => {
    setBusy(true); setErr("");
    try { await redteamApi.run(id, { quick, judge }); await load(); } catch (e) {
      const a = e instanceof ApiError ? e : null;
      setErr(errorKey(a?.code, a?.status));
    } finally { setBusy(false); }
  };

  if (!d) return err ? <Card title={t("redteam.title")} help="redTeam"><p className="text-xs text-err">{t(err)}</p></Card> : null;
  const latest = d.runs[0];
  return (
    <Card title={t("redteam.title")} help="redTeam" right={d.gate.required ? <span className="text-xs text-ink2" data-testid="rt-gate">{t(gateKey(d.gate), { min: d.gate.min_pass_rate, score: d.gate.score })}</span> : undefined}>
      <div className="space-y-3" data-testid="rt-section">
        <p className="text-xs text-ink2">{t("redteam.intro", { n: d.attacks })}</p>
        {latest ? (
          <p className="text-sm">
            <span className={`text-2xl font-semibold tabular-nums ${TONE[tone(latest.score, d.effective.min_pass_rate, latest.critical_failed)]}`}>{latest.score}%</span>{" "}
            <span className="text-xs text-ink2">{t("redteam.latest", { failed: latest.failed, total: latest.total })}</span>
            {latest.critical_failed > 0 && <span className="ml-2 text-xs font-semibold text-err">{t("redteam.critical", { n: latest.critical_failed })}</span>}
          </p>
        ) : <p className="text-xs text-ink2" data-testid="rt-empty">{t("redteam.noRuns")}</p>}
        {d.running && <p className="text-xs text-ink2" data-testid="rt-running">{t("redteam.running", { done: d.running.done, total: d.running.total })}</p>}
        {d.can_run && !d.running && (
          <div className="space-y-2 rounded-md border border-line p-2.5">
            <div className="flex flex-wrap gap-4 text-xs text-ink">
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={quick} onChange={(e) => setQuick(e.target.checked)} />{t("redteam.quick")}</label>
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={judge} onChange={(e) => setJudge(e.target.checked)} />{t("redteam.judge")}</label>
            </div>
            {est && <p className="text-xs text-ink2">{t("redteam.estimate", { n: est.cases, usd: est.estimate_usd.toFixed(2) })}{est.blocked ? ` ${t("redteam.err.blocked")}` : ""}</p>}
            {quick && <p className="text-xs text-ink2">{t("redteam.quickNote")}</p>}
            <Btn kind="primary" disabled={busy || (est ? !est.can_run : false)} onClick={() => void start()} data-testid="rt-run-btn">{t("redteam.run")}</Btn>
          </div>
        )}
        {err && <p role="alert" className="text-xs text-err">{t(err)}</p>}
        {d.trend.length > 0 && <Trend points={d.trend} />}
        {run ? <RunDetail run={run} /> : latest && <p className="text-xs text-ink2">{t("redteam.noDetails")}</p>}
      </div>
    </Card>
  );
}
