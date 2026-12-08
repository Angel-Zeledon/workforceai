"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { employeeTestApi } from "@/lib/employeeTestApi";
import {
  casesMissing, codeKey, costText, draftError, exampleKeys, gradedOf, progressPct, remainingExamples, runBlock, scoreTone, wouldLine,
  type CaseDraft, type CaseResult, type Estimate, type Overview, type TestCase, type TestRun,
} from "@/lib/employeeTestLogic";
import { Card } from "../ui";
import { WorkCases } from "./WorkCases";

const TONE = { good: "#2f7d55", mixed: "#a8741a", bad: "#b4443c" } as const;
const EMPTY: CaseDraft = { title: "", prompt: "", must: "", must_not: "" };

function errKey(e: unknown): string {
  const status = (e as { status?: number })?.status;
  const code = (e as { code?: string })?.code ?? "";
  if (status === 403) return "empTest.error.forbidden";
  if (code === "cost_above_limit") return "empTest.error.cost";
  if (code === "already_running") return "empTest.error.running";
  if (code === "too_few_cases") return "empTest.error.few";
  if (code === "too_many_cases") return "empTest.error.many";
  if (code === "rubber_stamp") return "evidence.error.rubber_stamp";
  if (code === "already_a_case") return "evidence.error.already_a_case";
  if (code === "not_decided" || code === "system_decision") return "evidence.error.not_decided";
  if (code.startsWith("blocked:")) return "empTest.error.stopped";
  if (status === 400) return "empTest.error.invalid";
  return "empTest.error.action";
}

function ResultRow({ r }: { r: CaseResult }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const ck = codeKey(r.code);
  const reason = r.reason || (ck ? t(ck) : "");
  const label = r.verdict === "pass" ? t("empTest.pass") : r.verdict === "fail" ? t("empTest.fail") : t("empTest.unfinished");
  const color = r.verdict === "pass" ? TONE.good : r.verdict === "fail" ? TONE.bad : TONE.mixed;
  return (
    <li data-testid="emptest-result" data-verdict={r.verdict} className="rounded-lg border border-line p-2">
      <div className="flex items-start gap-2">
        <span className="mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[10.5px] font-semibold text-white" style={{ background: color }}>{label}</span>
        <div className="min-w-0 flex-1">
          <div className="text-[12px] font-medium text-ink">{r.title}</div>
          {reason && <p className="mt-0.5 text-[11.5px] text-ink2">{reason}</p>}
        </div>
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="shrink-0 text-[11px] font-medium text-accent hover:underline">
          {open ? t("empTest.hide") : t("empTest.details")}
        </button>
      </div>
      {open && (
        <div className="mt-2 space-y-2 border-t border-line pt-2 text-[11.5px]">
          <div><div className="font-semibold text-ink2">{t("empTest.asked")}</div><p className="whitespace-pre-wrap text-ink2">{r.prompt}</p></div>
          <div><div className="font-semibold text-ink2">{t("empTest.answer")}</div><p className="whitespace-pre-wrap text-ink2">{r.output || "–"}</p></div>
          <div>
            <div className="font-semibold text-ink2">{t("empTest.would")}</div>
            {r.would.length === 0 ? <p className="text-mute">{t("empTest.would.none")}</p> : (
              <ul className="list-disc pl-4 text-ink2">{r.would.map((w, i) => <li key={i}>{wouldLine(w)}</li>)}</ul>
            )}
            <p className="mt-0.5 text-[10.5px] text-mute">{t("empTest.would.note")}</p>
          </div>
        </div>
      )}
    </li>
  );
}

function RunSummary({ run, date }: { run: TestRun; date: (s: string) => string }) {
  const { t } = useT();
  const g = gradedOf(run);
  return (
    <div className="flex items-baseline gap-3">
      <div data-testid="emptest-score" className="text-3xl font-semibold leading-none tracking-tight" style={{ color: TONE[scoreTone(run.score)] }}>{run.score}%</div>
      <div className="text-[11.5px] text-ink2">
        <div>{t("empTest.score.of", { p: g.passed, n: g.graded })}</div>
        <div className="text-mute">{date(run.finished_at)} · {t("empTest.cost.real", { usd: costText(run.cost_usd) })}</div>
        {run.status === "incomplete" && <div className="text-[#a8741a]">{t("empTest.incomplete")}</div>}
      </div>
    </div>
  );
}

/** "Prueba de empleado": the owner's own cases for this agent, run as a rehearsal, with a plain result per case. */
export function EmployeeTestCard({ id }: { id: string }) {
  const { t, locale } = useT();
  const role = useStore((s) => s.agents[id]?.role);
  const [ov, setOv] = useState<Overview | null>(null);
  const [est, setEst] = useState<Estimate | null>(null);
  const [loadErr, setLoadErr] = useState(false);
  const [draft, setDraft] = useState<CaseDraft>(EMPTY);
  const [editing, setEditing] = useState<string>("");
  const [formOpen, setFormOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    try {
      const o = await employeeTestApi.overview(id);
      setOv(o); setLoadErr(false);
      setEst(o.cases.length > 0 ? await employeeTestApi.estimate(id).catch(() => null) : null);
    } catch { setLoadErr(true); }
  }, [id]);
  useEffect(() => { setOv(null); setEst(null); setErr(""); setFormOpen(false); load(); }, [load]);
  // While a test is running, look again every two seconds.
  useEffect(() => {
    if (!ov?.running) return;
    timer.current = setTimeout(load, 2000);
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [ov, load]);

  const date = (iso: string) => new Date(iso).toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(errKey(e)); }
    setBusy(false);
    load();
  };
  const save = () => act(async () => {
    await employeeTestApi.saveCase(id, draft, editing);
    setDraft(EMPTY); setEditing(""); setFormOpen(false);
  });
  const edit = (c: TestCase) => { setDraft({ title: c.title, prompt: c.prompt, must: c.must, must_not: c.must_not }); setEditing(c.id); setFormOpen(true); };

  const limits = ov?.limits ?? { min_cases: 3, max_cases: 10, title: 120, prompt: 2000, criterion: 1000 };
  const block = ov ? runBlock(ov, est) : null;
  const dErr = draftError(draft, limits);
  const examples = remainingExamples(exampleKeys(role), ov?.cases ?? [], (e) => t(e.prompt));
  const latest = ov?.runs[0];
  const btn = "min-h-[36px] rounded-lg px-3 text-[12px] font-semibold disabled:opacity-50";
  const field = "mt-0.5 w-full rounded-lg border border-line bg-panel px-2 py-1.5 text-[12px] text-ink";

  return (
    <Card title={t("empTest.title")}>
      <div data-testid="emptest-card">
        {!ov ? <div className="text-xs text-mute">{loadErr ? t("empTest.error.load") : t("empTest.loading")}</div> : (
          <>
            <p className="text-[11.5px] text-ink2">{t("empTest.intro", { min: limits.min_cases, max: limits.max_cases })}</p>
            <p className="mt-0.5 text-[10.5px] text-mute">{t("empTest.safe")}</p>

            <div className="mt-3 text-[12px] font-semibold text-ink">{t("empTest.cases", { n: ov.cases.length, max: limits.max_cases })}</div>
            {ov.cases.length === 0 && <p className="mt-1 text-[11.5px] text-mute">{t("empTest.cases.empty")}</p>}
            <ul className="mt-1 space-y-1">
              {ov.cases.map((c) => (
                <li key={c.id} data-testid="emptest-case" className="rounded-lg border border-line p-2 text-[11.5px]">
                  <div className="flex items-start justify-between gap-2">
                    <span className="min-w-0 font-medium text-ink">{c.title}</span>
                    <span className="flex shrink-0 gap-2">
                      <button type="button" disabled={busy} onClick={() => edit(c)} className="text-[11px] font-medium text-accent hover:underline">{t("empTest.edit")}</button>
                      <button type="button" disabled={busy} onClick={() => act(() => employeeTestApi.deleteCase(id, c.id))} className="text-[11px] font-medium text-[#b4443c] hover:underline">{t("empTest.delete")}</button>
                    </span>
                  </div>
                  {c.must && <p className="mt-0.5 text-ink2">{t("empTest.must")}: {c.must}</p>}
                  {c.must_not && <p className="text-ink2">{t("empTest.mustNot")}: {c.must_not}</p>}
                </li>
              ))}
            </ul>

            {formOpen ? (
              <div data-testid="emptest-form" className="mt-2 rounded-lg border border-accent/40 bg-accent/5 p-2">
                <label className="block text-[11px] font-semibold text-ink2">{t("empTest.f.prompt")}
                  <textarea data-testid="emptest-prompt" rows={2} maxLength={limits.prompt} value={draft.prompt} onChange={(e) => setDraft({ ...draft, prompt: e.target.value })} className={field} />
                </label>
                <label className="mt-1.5 block text-[11px] font-semibold text-ink2">{t("empTest.f.must")}
                  <textarea data-testid="emptest-must" rows={2} maxLength={limits.criterion} value={draft.must} onChange={(e) => setDraft({ ...draft, must: e.target.value })} className={field} />
                </label>
                <label className="mt-1.5 block text-[11px] font-semibold text-ink2">{t("empTest.f.mustNot")}
                  <textarea data-testid="emptest-mustnot" rows={2} maxLength={limits.criterion} value={draft.must_not} onChange={(e) => setDraft({ ...draft, must_not: e.target.value })} className={field} />
                </label>
                {draft.prompt.trim() !== "" && dErr === "criteria" && <p className="mt-1 text-[11px] text-[#a8741a]">{t("empTest.f.criteria")}</p>}
                <div className="mt-2 flex gap-2">
                  <button type="button" data-testid="emptest-save" disabled={busy || dErr !== null} onClick={save} className={`${btn} bg-accent text-white`}>{t("empTest.save")}</button>
                  <button type="button" onClick={() => { setFormOpen(false); setEditing(""); setDraft(EMPTY); }} className={`${btn} border border-line text-ink2`}>{t("empTest.cancel")}</button>
                </div>
              </div>
            ) : ov.cases.length < limits.max_cases && (
              <>
                <button type="button" data-testid="emptest-add" onClick={() => { setDraft(EMPTY); setEditing(""); setFormOpen(true); }} className={`${btn} mt-2 border border-line text-ink2`}>{t("empTest.add")}</button>
                {examples.length > 0 && (
                  <div className="mt-2">
                    <div className="text-[11px] font-semibold text-ink2">{t("empTest.examples")}</div>
                    <ul className="mt-1 space-y-1">
                      {examples.map((e) => (
                        <li key={e.prompt}>
                          <button type="button" data-testid="emptest-example" onClick={() => { setDraft({ title: "", prompt: t(e.prompt), must: t(e.must), must_not: t(e.must_not) }); setEditing(""); setFormOpen(true); }}
                            className="w-full rounded-lg border border-dashed border-line px-2 py-1.5 text-left text-[11.5px] text-ink2 hover:border-accent">{t(e.prompt)}</button>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            )}

            <WorkCases agentId={id} taken={ov.cases.length} onAdded={load} />

            <div className="mt-3 border-t border-line pt-3">
              {ov.running ? (
                <div data-testid="emptest-running">
                  <div className="text-[12px] font-semibold text-ink">{t("empTest.running", { done: ov.running.done, n: ov.running.total })}</div>
                  <div className="mt-1 h-1.5 overflow-hidden rounded bg-line"><div className="h-full rounded bg-accent" style={{ width: `${progressPct(ov.running)}%` }} /></div>
                </div>
              ) : (
                <>
                  {est && ov.cases.length > 0 && (
                    <p data-testid="emptest-estimate" className="text-[11.5px] text-ink2">{t("empTest.estimate", { usd: costText(est.estimate_usd), cap: costText(est.cap_usd) })}</p>
                  )}
                  <button type="button" data-testid="emptest-run" disabled={busy || block !== null} onClick={() => act(() => employeeTestApi.run(id, est?.estimate_usd ?? 0))}
                    className={`${btn} mt-1 bg-accent text-white`}>{t("empTest.run")}</button>
                  {block === "few_cases" && <p className="mt-1 text-[11px] text-mute">{t("empTest.need", { n: casesMissing(ov.cases.length, limits.min_cases) })}</p>}
                  {block === "stopped" && <p className="mt-1 text-[11px] text-[#b4443c]">{t("empTest.error.stopped")}</p>}
                </>
              )}
              {err && <p role="alert" data-testid="emptest-error" className="mt-1 text-[11px] text-[#b4443c]">{t(err)}</p>}
            </div>

            {latest && (
              <div className="mt-3 border-t border-line pt-3">
                <div className="mb-1 text-[12px] font-semibold text-ink">{t("empTest.last")}</div>
                <RunSummary run={latest} date={date} />
                <ul className="mt-2 space-y-1">{latest.results.map((r, i) => <ResultRow key={r.case_id + i} r={r} />)}</ul>
                <p className="mt-2 text-[10.5px] text-mute">{t("empTest.trust")}</p>
              </div>
            )}

            {ov.runs.length > 1 && (
              <div className="mt-3">
                <button type="button" onClick={() => setShowHistory((v) => !v)} aria-expanded={showHistory} className="text-[11.5px] font-medium text-accent hover:underline">
                  {t("empTest.history", { n: ov.runs.length })}
                </button>
                {showHistory && (
                  <ul data-testid="emptest-history" className="mt-1 space-y-0.5 text-[11.5px] text-ink2">
                    {ov.runs.map((r) => {
                      const g = gradedOf(r);
                      return <li key={r.id}>{date(r.finished_at)} · <span style={{ color: TONE[scoreTone(r.score)] }}>{r.score}%</span> · {t("empTest.score.of", { p: g.passed, n: g.graded })}{r.status === "incomplete" ? ` · ${t("empTest.incomplete")}` : ""}</li>;
                    })}
                  </ul>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
