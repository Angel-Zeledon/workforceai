"use client";
import { useEffect, useMemo, useState } from "react";
import { useStore } from "@/lib/store";
import { useT, trOrKey } from "@/lib/i18n";
import { estimatePlan, fmtDuration, isGroup, leaves, validatePlan } from "@/lib/projects/calc";
import { MOCK } from "@/lib/config";
import { limitCode, projectsApi } from "@/lib/projects/api";
import { useProjects } from "@/lib/projects/store";
import type { ProjectDetail as ProjectDetailT, ProjectInputs, ProjectNode } from "@/lib/projects/types";
import { Btn, Card, Progress, useAgentName } from "../ui";
import { Kpi, fmtMoney, useNodeTitle } from "./shared";
import { InputsCard } from "./InputsCard";

/** Draft review: editable tree (titles, agents), live estimate (P50-P90 range), validation and launch. */
export function DraftEditor() {
  const { t } = useT();
  const detail = useProjects((s) => s.detail)!;
  const patchPlan = useProjects((s) => s.patchPlan);
  const launch = useProjects((s) => s.launch);
  const agentOrder = useStore((s) => s.agentOrder);
  const title = useNodeTitle();
  const p = detail.project;
  const planning = detail.planning;
  const count = leaves(detail.nodes).length;
  const est = useMemo(() => detail.estimate ?? estimatePlan(detail.nodes, detail.objectives), [detail.estimate, detail.nodes, detail.objectives]);
  const issues = useMemo(() => validatePlan(detail.nodes, agentOrder), [detail.nodes, agentOrder]);
  const [budget, setBudget] = useState("");
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  // H1: the data the project needs; launching without the required ones is an explicit choice
  const [inputs, setInputs] = useState<ProjectInputs | null>(detail.inputs ?? null);
  const [proceed, setProceed] = useState(false);
  useEffect(() => { setInputs(detail.inputs ?? null); }, [detail.inputs]);
  const inputsBlock = !!inputs && !inputs.ready && !proceed;
  useEffect(() => { if (!planning && p.budget_usd > 0 && budget === "") setBudget(String(p.budget_usd)); }, [planning, p.budget_usd, budget]);
  // the real backend plans big projects in the background: poll until the planner is done
  const planningRunning = !!planning || detail.planner?.status === "running";
  useEffect(() => {
    if (MOCK || !planningRunning) return;
    const id = setInterval(() => { projectsApi.get(p.id).then((d) => { if (useProjects.getState().activeId === p.id) useProjects.setState({ detail: d }); }).catch(() => {}); }, 2000);
    return () => clearInterval(id);
  }, [planningRunning, p.id]);
  const b = Number(budget);
  const under = b > 0 && b < est.total.p50_usd;
  const errors = issues.filter((i) => i.severity === "error");
  const canLaunch = !planning && !errors.length && b > 0 && (!under || ack) && !busy && !inputsBlock;
  const doLaunch = async () => {
    setBusy(true); setErr("");
    try { await launch({ approved_budget_usd: b, acknowledge_underbudget: ack, ...(inputs && !inputs.ready && proceed ? { proceed_without_inputs: true } : {}) }); } catch (e) {
      const lc = limitCode(e);
      const d = String((e as { detail?: string })?.detail ?? "");
      setErr(lc ? t(`pv.limit.${lc}`) : d.includes("planning_in_progress") ? t("pv.launch.planning") : d.includes("inputs_required") ? t("pv.launch.inputsRequired") : t("pv.launch.error"));
      setBusy(false);
    }
  };

  return (
    <div data-testid="draft-editor" className="grid gap-5 xl:grid-cols-3 [&>*]:min-w-0">
      <div className="space-y-4 xl:col-span-2">
        {inputs && <InputsCard projectId={p.id} inputs={inputs} onChange={setInputs} proceed={proceed} onProceed={setProceed} />}
        <Card title={t("pv.draft.plan")} right={<span data-testid="draft-node-count" data-count={count} className="font-mono text-[11px] text-mute">{t("pv.card.nodes", { count })}</span>}>
          <PlannerNotice detail={detail} />
          {planning && (
            <div className="mb-3">
              <div className="mb-1 text-[11px] font-semibold text-violet-700">{t("pv.draft.planning", { done: planning.done, total: planning.total })}</div>
              <Progress value={planning.total ? (planning.done / planning.total) * 100 : 0} color="#7c6bb0" />
            </div>
          )}
          <div className="space-y-4">
            {detail.objectives.map((o) => (
              <div key={o.id} data-testid={`draft-objective-${o.id}`} className="ac-pop rounded-xl border border-line bg-panel2 p-3">
                <div className="text-[13px] font-semibold text-ink">{title(o)}</div>
                {detail.nodes.filter((g) => isGroup(g) && g.objective_id === o.id).map((g) => (
                  <div key={g.id} className="mt-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-mute">{title(g)}</div>
                    <div className="mt-1 space-y-1">
                      {detail.nodes.filter((n) => n.parent_id === g.id).map((n) => (
                        <DraftRow key={n.id} n={n} agents={agentOrder} onChange={(fields) => patchPlan([{ op: "update", id: n.id, fields }])} />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </Card>
      </div>

      <div className="space-y-4">
        <Card title={t("pv.est.title")}>
          {/* "Costo probable: $0,03 (hasta $0,06)": no P50/P90, model or confidence on screen; those live in "Ver cómo se calculó" */}
          <Kpi label={t("pv.est.p50")} value={<span data-testid="estimate-p50" data-usd={est.total.p50_usd}>{fmtMoney(est.total.p50_usd)}</span>}
            sub={<span data-testid="estimate-p90" data-usd={est.total.p90_usd}>{t("pv.est.upTo", { usd: fmtMoney(est.total.p90_usd) })}</span>} />
          <div className="mt-3 text-[11px] text-mute">
            {t("pv.est.duration", { p50: fmtDuration(est.duration.p50_seconds), p90: fmtDuration(est.duration.p90_seconds) })}
            <details data-testid="estimate-how" className="mt-1">
              <summary className="cursor-pointer font-semibold text-accent">{t("pv.est.how")}</summary>
              <div className="mt-1">{t("pv.est.basis", { basis: t(`pv.est.basis.${est.basis}`), model: est.model, confidence: t(`pv.est.conf.${est.confidence}`) })}</div>
            </details>
          </div>
          {est.warnings.map((w, i) => <div key={i} className="mt-2 rounded-xl bg-amber-500/10 px-2 py-1 text-[11px] text-amber-800">{t(w.key, { objective: title(detail.objectives.find((o) => o.id === w.params?.id) ?? { title: "" }) })}</div>)}
        </Card>

        <Card title={t("pv.quality.title")}>
          <label className="block text-[11px] font-semibold text-mute">{t("pv.quality.review")}
            <select data-testid="quality-review-select" value={detail.quality?.review ?? "off"} onChange={(e) => patchPlan([{ op: "set_quality", fields: { review: e.target.value as "off" | "low_confidence" | "always" } }])}
              className="mt-1 w-full rounded-lg border border-line-strong bg-panel px-2 py-1 text-[12px] text-ink">
              {(["off", "low_confidence", "always"] as const).map((m) => <option key={m} value={m}>{t(`pv.quality.mode.${m}`)}</option>)}
            </select>
          </label>
          <div className="mt-1 text-[10px] text-mute">{t("pv.quality.hint")}</div>
        </Card>

        <Card title={t("pv.validate.title")}>
          {errors.length === 0 ? (
            <div data-testid="validate-ok" className="text-[12px] font-semibold text-emerald-700">{t("pv.validate.ok")}</div>
          ) : (
            <ul className="space-y-1 text-[11px] text-red-700">
              {errors.map((i, k) => <li key={k}>{t(`pv.validate.${i.code}`)}{i.node_id ? ` · ${title(detail.nodes.find((n) => n.id === i.node_id) ?? { title: "" })}` : ""}</li>)}
            </ul>
          )}
        </Card>

        <Card title={t("pv.launch.title")}>
          <label className="block text-[11px] font-semibold text-mute">{t("pv.launch.budget")}
            <input data-testid="budget-input" type="number" min="0" step="0.001" value={budget} onChange={(e) => { setBudget(e.target.value); setAck(false); }}
              className="mt-1 w-full rounded-xl border border-line-strong bg-panel px-3 py-2 font-mono text-sm text-ink outline-none focus:border-accent" />
          </label>
          <div className="mt-1 text-[10px] text-mute">{t("pv.launch.suggested", { usd: fmtMoney(Math.ceil(est.total.p90_usd * 1.1 * 1000) / 1000) })}</div>
          {under && (
            <div data-testid="underbudget-warning" className="mt-2 rounded-xl bg-amber-500/10 p-2 text-[11px] text-amber-800">
              {t("pv.launch.underbudget", { p50: fmtMoney(est.total.p50_usd) })}
              <label className="mt-1 flex items-center gap-2 font-semibold">
                <input data-testid="launch-ack-underbudget" type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                {t("pv.launch.ack")}
              </label>
            </div>
          )}
          {inputsBlock && <div data-testid="launch-blocked-inputs" className="mt-2 rounded-xl bg-amber-500/10 p-2 text-[11px] text-amber-800">{t("pv.launch.inputsBlocked", { count: inputs!.missing.length })}</div>}
          {err && <div className="mt-2 text-[11px] text-red-700">{err}</div>}
          <Btn data-testid="launch-confirm" kind="primary" className="mt-3 w-full" disabled={!canLaunch} onClick={doLaunch}>{t("pv.launch.confirm")}</Btn>
        </Card>
      </div>
    </div>
  );
}

function DraftRow({ n, agents, onChange }: { n: ProjectNode; agents: string[]; onChange: (f: { title?: string; agent_id?: string; acceptance?: string[] }) => void }) {
  const { t } = useT();
  const title = useNodeTitle();
  const agentName = useAgentName();
  const [text, setText] = useState(title(n));
  const shown = title(n);
  useEffect(() => { setText(shown); }, [shown]);
  const human = n.kind === "gate" || n.kind === "milestone" || n.kind === "wait";
  const commit = () => { if (text !== shown) onChange({ title: text }); };
  const [acc, setAcc] = useState((n.acceptance ?? []).join("\n"));
  const accShown = (n.acceptance ?? []).join("\n");
  useEffect(() => { setAcc(accShown); }, [accShown]);
  const commitAcc = () => { if (acc !== accShown) onChange({ acceptance: acc.split("\n").map((c) => c.trim()).filter(Boolean) }); };
  return (
    <div>
    {/* phones: kind, agent and cost on one line, the title under them at full width; from sm up, one row */}
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 sm:flex-nowrap">
      <span className="order-1 min-w-0 flex-1 truncate text-[9px] font-semibold uppercase tracking-wide text-mute sm:order-none sm:w-14 sm:flex-none sm:shrink-0">{t(`pv.kind.${n.kind}`)}</span>
      <input data-testid="draft-node-title-input" value={text} onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
        className="order-3 min-w-0 flex-1 basis-full rounded-lg border border-line-strong bg-panel px-2 py-1 text-[12px] text-ink outline-none focus:border-accent sm:order-none sm:basis-auto" />
      {human ? <span className="order-2 w-[88px] shrink-0 text-[11px] text-mute sm:order-none sm:w-[110px]">{t("pv.human")}</span> : (
        <select data-testid="draft-node-agent-select" value={n.agent_id ?? ""} onChange={(e) => onChange({ agent_id: e.target.value })} className="order-2 w-[110px] shrink-0 rounded-lg border border-line-strong bg-panel px-1 py-1 text-[11px] text-ink sm:order-none">
          {!n.agent_id && <option value="">—</option>}
          {agents.map((a) => <option key={a} value={a}>{agentName(a).split(" ")[0]}</option>)}
        </select>
      )}
      <span className="order-2 w-14 shrink-0 text-right font-mono text-[10px] text-mute sm:order-none sm:w-16">{n.est_cost_usd ? fmtMoney(n.est_cost_usd) : "—"}</span>
    </div>
    {!human && (n.kind === "task" || n.kind === "subtask") && (
      <textarea data-testid="draft-node-acceptance-input" value={acc} rows={acc ? Math.min(4, acc.split("\n").length) : 1} onChange={(e) => setAcc(e.target.value)} onBlur={commitAcc}
        placeholder={t("pv.quality.acceptancePlaceholder")} className="mt-1 w-full rounded-lg sm:ml-16 sm:w-[calc(100%-4rem)] border border-line bg-panel px-2 py-1 text-[11px] text-ink outline-none focus:border-accent" />
    )}
    </div>
  );
}

/** Failure or fallback of the planner of a goal-based project: visible, never silent. */
function PlannerNotice({ detail }: { detail: ProjectDetailT }) {
  const { t } = useT();
  const pl = detail.planner;
  if (!pl || (pl.status !== "failed" && pl.status !== "degraded")) return null;
  const reason = pl.code ? trOrKey(`pv.planner.code.${pl.code}`, "err.c.internal") : "";
  const failedPhases = pl.failed_phases?.length ? pl.failed_phases.join(", ") : "";
  return (
    <div data-testid="planner-notice" data-status={pl.status} data-code={pl.code ?? ""} className="mb-3 rounded-xl bg-amber-500/10 p-2 text-[11px] text-amber-800">
      <div>{t(pl.status === "failed" ? "pv.planner.failed" : "pv.planner.degraded", { reason })}</div>
      {failedPhases && <div className="mt-1">{t("pv.planner.phases", { phases: failedPhases })}</div>}
    </div>
  );
}
