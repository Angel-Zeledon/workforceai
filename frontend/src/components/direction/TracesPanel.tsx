"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { useT, fmtDateTime } from "@/lib/i18n";
import { API_URL } from "@/lib/config";
import { authFetch } from "@/lib/session";
import { observabilityApi, type SessionRow, type SessionTrace } from "@/lib/observabilityApi";
import { accessKey, fmtMs, stepKey, toolStepLabel, usd, versionNote } from "@/lib/observabilityLogic";
import { hasKey } from "@/lib/i18n-core";
import { Btn, Card, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

type Scope = "mine" | "branch" | "all";

/** Session traces: the list of conversations a person may read and, for one, everything that happened from the question
 *  to the deliverable. Free text arrives already redacted. Contract: backend/internal/api/session_trace.go. */
export function TracesPanel({ scopes = ["mine"], dept }: { scopes?: Scope[]; dept?: string | null }) {
  const { t } = useT();
  const [scope, setScope] = useState<Scope>(scopes[0]);
  const [rows, setRows] = useState<SessionRow[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [sel, setSel] = useState<{ trace: SessionTrace; access: string } | null>(null);
  const [selErr, setSelErr] = useState<unknown>(null);

  const load = useCallback(async () => {
    setRows(null);
    try { setRows((await observabilityApi.traces(scope)).sessions); setErr(null); } catch (e) { setErr(e); }
  }, [scope]);
  useEffect(() => { void load(); }, [load]);

  const shown = rows ? (dept ? rows.filter((r) => r.office_name === dept) : rows) : [];

  const open = async (id: string) => {
    setSelErr(null);
    try { setSel(await observabilityApi.trace(id)); } catch (e) { setSel(null); setSelErr(e); }
  };
  // «Ver traza» under an answer of the chat arrives as /trazas?id=<request>: that trace opens at once
  useEffect(() => {
    const id = typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("id") ?? "";
    if (id) void open(id);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="mx-auto grid max-w-5xl gap-4 px-4 py-4 sm:px-6" data-testid="traces-panel">
      <p className="text-[13px] text-ink2">{t("trace.intro")} <ConceptHelp id="trace" className="ml-1.5" /></p>
      {scopes.length > 1 && (
        <div role="group" aria-label={t("trace.scope.label")} className="flex w-fit rounded-[10px] border border-line bg-panel p-0.5 text-[12.5px] font-medium">
          {scopes.map((s) => (
            <button key={s} type="button" aria-pressed={scope === s} onClick={() => { setScope(s); setSel(null); }}
              className={`min-h-9 rounded-[8px] px-3 transition ${scope === s ? "bg-accent text-white" : "text-ink2 hover:bg-panel2"}`}>{t(`trace.scope.${s}`)}</button>
          ))}
        </div>
      )}
      {dept && <p className="text-[12.5px] font-medium text-ink" data-testid="traces-dept">{t("co.trace.dept", { name: dept })}</p>}
      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "trace.err.load" }} />}
      {!rows && err == null && <Loading rows={3} />}
      {rows && shown.length === 0 && <p className="text-[13px] text-mute" data-testid="traces-empty">{t("trace.empty")}</p>}
      {rows && shown.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-panel" data-testid="traces-list">
          {shown.map((r) => (
            <li key={r.request_id}>
              <button type="button" onClick={() => void open(r.request_id)} className="flex min-h-12 w-full flex-wrap items-center gap-x-3 gap-y-0.5 px-3 py-2 text-left hover:bg-panel2">
                <span className="min-w-0 flex-1 truncate text-[13.5px] text-ink">{r.title}</span>
                <span className="text-[12px] text-mute">{[r.office_name, r.asked_by].filter(Boolean).join(" · ")}</span>
                <span className="text-[12px] text-mute">{fmtDateTime(r.created_at)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {selErr != null && <ErrorNote err={selErr} context={{ fallbackKey: "trace.err.open" }} />}
      {sel && <TraceDetail sel={sel} onClose={() => setSel(null)} onError={setSelErr} />}
    </div>
  );
}

/** Downloads the trace of one conversation (the server redacts it). */
export async function downloadTrace(id: string, format: "json" | "csv") {
  const res = await authFetch(`${API_URL}/requests/${encodeURIComponent(id)}/trace/export?format=${format}`, { cache: "no-store" });
  if (!res.ok) throw new Error("export");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = `trace-${id}.${format}`; a.click();
  URL.revokeObjectURL(url);
}

/** What happened in one conversation, step by step, with its two exports. Shared by the traces page and the department's activity. */
export function TraceDetail({ sel, onClose, onError }: { sel: { trace: SessionTrace; access: string }; onClose: () => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const exportAs = (format: "json" | "csv") => { void downloadTrace(sel.trace.request_id, format).catch(onError); };
  return (
    <Card title={sel.trace.title} right={<span className="text-[12px] text-mute">{t(accessKey(sel.access))}</span>}>
      <div data-testid="trace-detail" className="grid gap-3">
        <p className="text-[12.5px] text-ink2">
          {t("trace.totals", { calls: sel.trace.totals.model_calls, tools: sel.trace.totals.tool_calls, approvals: sel.trace.totals.approvals, cost: usd(sel.trace.totals.cost_usd) })}
          {sel.trace.redacted ? ` ${t("trace.redacted")}` : ""}
        </p>
        <ol className="space-y-2">
          {sel.trace.steps.map((s, i) => (
            <li key={i} className="rounded-[10px] border border-line px-3 py-2 text-[12.5px]">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-ink">{t(stepKey(s.kind))}</span>
                {s.agent && <span className="text-ink2">{s.agent}</span>}
                {versionNote(s.agent_version) != null && <span className="text-mute" data-testid="trace-agent-version">{t("trace.agentVersion", { n: versionNote(s.agent_version)! })}</span>}
                {s.tool && <span className="text-ink2">{toolStepLabel(s.tool, s.action, (k) => (hasKey(k) ? t(k) : undefined))}</span>}
                {s.latency_ms ? <span className="text-mute">{fmtMs(s.latency_ms)}</span> : null}
                {s.cost_usd ? <span className="text-mute">{usd(s.cost_usd)}</span> : null}
                {s.waited_ms ? <span className="text-mute">{t("trace.waited", { time: fmtMs(s.waited_ms) })}</span> : null}
                <span className="ml-auto text-mute">{fmtDateTime(s.at)}</span>
              </div>
              {s.text && <p className="mt-1 text-ink2">{s.text}</p>}
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap gap-2">
          <Btn onClick={() => exportAs("csv")} data-testid="trace-export-csv">{t("trace.export.csv")}</Btn>
          <Btn onClick={() => exportAs("json")} data-testid="trace-export-json">{t("trace.export.json")}</Btn>
          <Btn onClick={onClose}>{t("common.close")}</Btn>
        </div>
      </div>
    </Card>
  );
}
