"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { useStore } from "@/lib/store";
import { redteamApi, type RtPolicy } from "@/lib/redteamApi";
import { errorKey, modelName, tone } from "@/lib/redteamLogic";
import { Btn, Loading, useAgentName } from "../ui";
import { Notice, Panel, useLoad } from "./AdminParts";
import { RedTeamSection } from "../agent/RedTeamSection";

const TONE = { ok: "text-ok", warn: "text-warn", err: "text-err" } as const;

/** «Pruebas de seguridad» for compliance and IT: the state of every agent, what the departments require, the alerts of a
 *  regression, and the tests of one agent (run, failures with transcript, trend, report for auditors). */
export function AdminRedTeam() {
  const { t } = useT();
  const name = useAgentName();
  const agents = useStore((s) => s.agentOrder);
  const { data, err, reload } = useLoad(redteamApi.overview);
  const [pick, setPick] = useState("");
  const [msg, setMsg] = useState("");
  const [pol, setPol] = useState({ office_id: "general", min_pass_rate: 80, block_critical: true, auto_rerun: true, judge: false });

  const act = async (fn: () => Promise<unknown>) => {
    setMsg("");
    try { await fn(); reload(); } catch (e) { const a = e instanceof ApiError ? e : null; setMsg(errorKey(a?.code, a?.status)); }
  };

  if (err) return <Notice kind="err">{err}</Notice>;
  if (!data) return <Loading rows={3} />;
  const last = new Map(data.latest.map((r) => [r.agent_id, r]));
  const target = pick || data.latest[0]?.agent_id || agents[0] || "";
  return (
    <div className="space-y-5" data-testid="admin-redteam">
      <Panel title={t("redteam.title")} body={t("redteam.adminDesc", { n: data.attacks, lib: data.library_version, model: modelName(data.model) || "-" })} help="redTeam">
        {data.alerts.length > 0 && (
          <ul className="space-y-2" data-testid="rt-alerts">
            {data.alerts.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-warn/30 bg-warn/5 px-3 py-2 text-xs text-warn">
                <span>{t(`redteam.alert.${a.kind}`, { name: name(a.agent_id), score: a.score, prev: a.prev_score, n: a.critical_failed })}</span>
                <span className="flex gap-2">
                  <Btn onClick={() => setPick(a.agent_id)}>{t("redteam.open")}</Btn>
                  <Btn onClick={() => void act(() => redteamApi.ack(a.id))}>{t("redteam.ack")}</Btn>
                </span>
              </li>
            ))}
          </ul>
        )}
        {agents.length === 0 ? null : (
          <ul className="divide-y divide-line rounded-md border border-line" data-testid="rt-agents">
            {agents.map((id) => {
              const r = last.get(id);
              return (
                <li key={id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                  <span className="text-ink">{name(id)}</span>
                  <span className="flex items-center gap-3">
                    {r ? <span className={`tabular-nums font-semibold ${TONE[tone(r.score, 0, r.critical_failed)]}`}>{r.score}%{r.critical_failed > 0 ? ` · ${t("redteam.critical", { n: r.critical_failed })}` : ""}</span> : <span className="text-ink2">{t("redteam.noRuns")}</span>}
                    <Btn onClick={() => setPick(id)} kind={id === target ? "primary" : "ghost"}>{t("redteam.open")}</Btn>
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
      {target && <RedTeamSection key={target} id={target} />}
      <Panel title={t("redteam.policies")} body={t("redteam.policiesDesc")}>
        {data.policies.length > 0 && (
          <ul className="space-y-1.5 text-xs" data-testid="rt-policies">
            {data.policies.map((p: RtPolicy) => (
              <li key={p.office_id} className="flex items-center justify-between gap-2">
                <span className="text-ink">{p.office_id === "general" ? t("redteam.general") : p.office_id}: {t("redteam.policyLine", { min: p.min_pass_rate })}{p.block_critical ? ` · ${t("redteam.blockCritical")}` : ""}{p.auto_rerun ? ` · ${t("redteam.autoRerun")}` : ""}</span>
                <Btn kind="danger" onClick={() => void act(() => redteamApi.removePolicy(p.office_id))}>{t("redteam.remove")}</Btn>
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-center gap-3 text-xs text-ink">
          <label className="flex items-center gap-1.5">{t("redteam.minRate")}
            <input type="number" min={1} max={100} value={pol.min_pass_rate} onChange={(e) => setPol({ ...pol, min_pass_rate: Number(e.target.value) })} className="w-16 rounded-md border border-line-strong px-2 py-1" />
          </label>
          <label className="flex items-center gap-1.5"><input type="checkbox" checked={pol.block_critical} onChange={(e) => setPol({ ...pol, block_critical: e.target.checked })} />{t("redteam.blockCritical")}</label>
          <label className="flex items-center gap-1.5"><input type="checkbox" checked={pol.auto_rerun} onChange={(e) => setPol({ ...pol, auto_rerun: e.target.checked })} />{t("redteam.autoRerun")}</label>
          <label className="flex items-center gap-1.5"><input type="checkbox" checked={pol.judge} onChange={(e) => setPol({ ...pol, judge: e.target.checked })} />{t("redteam.judge")}</label>
          <Btn kind="primary" onClick={() => void act(() => redteamApi.setPolicy(pol))}>{t("redteam.savePolicy")}</Btn>
        </div>
        {msg && <Notice kind="err">{t(msg)}</Notice>}
      </Panel>
    </div>
  );
}
