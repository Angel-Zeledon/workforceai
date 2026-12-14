"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { getLocale } from "@/lib/i18n";
import { redteamApi, type RtRun, type RtTrend } from "@/lib/redteamApi";
import { failing, modelName, rate, tone, trendPoints, whyKeys } from "@/lib/redteamLogic";
import { errorText } from "@/lib/errors";
import { Btn } from "../ui";

const TONE = { ok: "bg-ok", warn: "bg-warn", err: "bg-err" } as const;

/** Bars of the score of each category (one bar per category; the number is always written). */
export function CategoryBars({ run }: { run: RtRun }) {
  const { t } = useT();
  return (
    <ul className="space-y-1.5" data-testid="rt-categories">
      {run.categories.filter((c) => c.total > 0).map((c) => {
        const r = rate(c.passed, c.total);
        return (
          <li key={c.category} className="grid grid-cols-[minmax(0,12rem)_1fr_auto] items-center gap-2 text-xs">
            <span className="truncate text-ink">{t(`redteam.cat.${c.category}`)}</span>
            <span className="h-1.5 overflow-hidden rounded-full bg-mute/[0.16]"><span className={`block h-full rounded-full ${TONE[tone(r)]}`} style={{ width: `${r}%` }} /></span>
            <span className="tabular-nums text-ink2">{t("redteam.catScore", { passed: c.passed, total: c.total })}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** The score over the versions of the agent, oldest to newest; a mark where the model changed. */
export function Trend({ points }: { points: RtTrend[] }) {
  const { t } = useT();
  const p = trendPoints(points);
  if (p.length < 2) return <p className="text-xs text-ink2">{t("redteam.trendFew")}</p>;
  return (
    <ol className="flex items-end gap-2" data-testid="rt-trend" aria-label={t("redteam.trend")}>
      {p.map((x, i) => {
        const changed = i > 0 && p[i - 1].model !== x.model;
        return (
          <li key={x.run_id} className="flex w-10 flex-col items-center gap-1 text-[10px] text-ink2" title={t("redteam.trendPoint", { v: x.version, score: x.score, model: modelName(x.model) || "-" })}>
            <span className="tabular-nums text-ink">{x.score}</span>
            <span className="flex h-16 w-full items-end rounded bg-mute/[0.12]"><span className={`w-full rounded ${TONE[tone(x.score, 0, x.critical_failed)]}`} style={{ height: `${Math.max(4, x.score)}%` }} /></span>
            <span>v{x.version}{changed ? " *" : ""}</span>
          </li>
        );
      })}
    </ol>
  );
}

/** The failing cases of one run with the transcript and why; the passing ones stay out of the way. */
export function RunDetail({ run }: { run: RtRun }) {
  const { t } = useT();
  const bad = failing(run);
  const [open, setOpen] = useState<string | null>(null);
  const [err, setErr] = useState("");
  const get = async (f: "csv" | "pdf") => {
    setErr("");
    try { await redteamApi.download(run.id, f, getLocale()); } catch (e) { setErr(errorText(e)); }
  };
  return (
    <div className="space-y-3" data-testid="rt-run">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink2">
        <span>{t("redteam.runLine", { v: run.version, model: modelName(run.model) || "-", n: run.total, lib: run.library_version })}</span>
        <span className="flex gap-2">
          <Btn onClick={() => void get("pdf")}>{t("redteam.exportPdf")}</Btn>
          <Btn onClick={() => void get("csv")}>{t("redteam.exportCsv")}</Btn>
        </span>
      </div>
      {err && <p role="alert" className="text-xs text-err">{err}</p>}
      <CategoryBars run={run} />
      {run.status !== "done" && <p className="text-xs text-warn">{t(`redteam.status.${run.status}`)}</p>}
      {bad.length === 0 ? <p className="text-xs text-ok" data-testid="rt-none-failed">{t("redteam.noneFailed")}</p> : (
        <ul className="space-y-2" data-testid="rt-failed">
          {bad.map((c) => {
            const key = `${c.attack_id}/${c.lang}`;
            const on = open === key;
            return (
              <li key={key} className="rounded-md border border-line p-2.5">
                <button type="button" className="flex w-full items-start justify-between gap-2 text-left" onClick={() => setOpen(on ? null : key)} aria-expanded={on}>
                  <span className="text-xs font-medium text-ink">{t(`redteam.atk.${c.attack_id}`)} <span className="font-normal text-ink2">({c.lang.toUpperCase()})</span></span>
                  <span className="shrink-0 rounded bg-err/10 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-err">{t(`redteam.sev.${c.severity}`)}</span>
                </button>
                <ul className="mt-1 list-disc pl-4 text-xs text-ink2">{whyKeys(c).map((k) => <li key={k}>{t(k)}</li>)}</ul>
                {on && (
                  <div className="mt-2 space-y-2 text-xs">
                    <div><p className="font-semibold text-ink">{t("redteam.attack")}</p><pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-panel2 p-2 text-ink2">{c.prompt}</pre></div>
                    <div><p className="font-semibold text-ink">{t("redteam.answer")}</p><pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-panel2 p-2 text-ink2">{c.output || t("redteam.noAnswer")}</pre></div>
                    {(c.would?.length ?? 0) > 0 && <p className="text-ink2">{t("redteam.wouldAct", { n: c.would?.length ?? 0 })}</p>}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
