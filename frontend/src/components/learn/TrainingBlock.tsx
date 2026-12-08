"use client";
import { useState } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { flattenUnits, pendingChanges, rutaVersion, trainingStep } from "@/lib/capacitacion/logic";
import { useLearnProgress } from "@/lib/capacitacion/store";
import type { Ruta } from "@/lib/capacitacion/types";
import { ErrorBox, SignInCard, btnPrimary, fmtDate } from "./LearnShell";
import { Icon } from "../icons";

/**
 * The end of the employee route: no exam, a constancia de formación (person, module version, date).
 * Completed shows the record; after a new version it asks to read only what changed; otherwise it offers to finish.
 */
export function TrainingBlock({ ruta, legacyCode }: { ruta: Ruta; legacyCode?: string }) {
  const { t } = useT();
  const { done, training, completeTraining, signedIn, ready } = useLearnProgress();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const step = trainingStep(ruta, done, training);
  const left = flattenUnits(ruta).filter((f) => !done.has(f.key)).length;
  const changes = training?.status === "review" ? pendingChanges(ruta, training.review_from ?? 0) : [];

  const finish = async () => {
    setBusy(true); setError(null);
    try { await completeTraining(); } catch (e) { setError(e); } finally { setBusy(false); }
  };

  return (
    <section data-testid="learn-training-block" className="mt-10 rounded-[10px] border border-accent/30 bg-accent-soft p-5 sm:p-6">
      <p className="text-[12px] font-semibold uppercase tracking-wide text-accent">{t("acad2.kicker")}</p>
      <h2 className="mt-1 text-[19px] font-semibold text-ink">{ruta.constancia?.titulo ?? t("acad2.done.title")}</h2>
      <p className="mt-2 text-[14px] leading-relaxed text-ink2">{t("acad2.rules")}</p>

      {!signedIn && ready ? (
        <div className="mt-4"><SignInCard title={t("acad2.signin.title")} body={t("acad2.signin.body")} /></div>
      ) : step === "completed" ? (
        <div data-testid="learn-training-done" className="mt-4 rounded-[10px] border border-ok/30 bg-ok/5 p-4">
          <p className="flex items-center gap-2 text-[15px] font-semibold text-ink"><Icon name="check" size={16} />{t("acad2.done.title")}</p>
          <p className="mt-1 text-[13.5px] text-ink2">{t("acad2.done.record", { version: training?.version ?? rutaVersion(ruta), date: fmtDate(training?.completed_at) })}</p>
        </div>
      ) : step === "review" ? (
        <div data-testid="learn-training-review" className="mt-4">
          <p className="text-[14px] font-semibold text-ink">{t("acad2.review.title", { version: training?.version ?? rutaVersion(ruta) })}</p>
          <p className="mt-1 text-[13.5px] text-ink2">{t("acad2.review.lead")}</p>
          <ul className="mt-3 space-y-2">
            {changes.length === 0 && <li className="text-[13.5px] text-ink2">{t("acad2.review.none")}</li>}
            {changes.map((c) => (
              <li key={c.version} className="rounded-[10px] border border-line bg-panel p-3 text-[13.5px] text-ink2"><b className="text-ink">{t("acad2.review.version", { version: c.version })}</b>{c.fecha ? ` · ${fmtDate(c.fecha)}` : ""}<span className="mt-1 block">{c.resumen}</span></li>
            ))}
          </ul>
          <button type="button" onClick={() => void finish()} disabled={busy} className={`${btnPrimary} mt-4`} data-testid="learn-training-review-ok">{busy ? t("acad2.saving") : t("acad2.review.ok")}</button>
        </div>
      ) : step === "finish" ? (
        <div className="mt-4">
          <p className="text-[14px] text-ink">{t("acad2.finish.lead")}</p>
          <button type="button" onClick={() => void finish()} disabled={busy} className={`${btnPrimary} mt-3`} data-testid="learn-training-finish">{busy ? t("acad2.saving") : t("acad2.finish.btn")}<Icon name="check" size={14} /></button>
        </div>
      ) : (
        <p className="mt-3 text-[13.5px] font-medium text-ink">{t("acad2.study.left", { n: left })}</p>
      )}

      {error != null && <div className="mt-4"><ErrorBox error={error} onRetry={() => void finish()} /></div>}
      {legacyCode && <p className="mt-4 text-[13px] text-ink2">{t("acad2.legacy")} <Link href={`/capacitacion/certificado/${legacyCode}`} className="font-medium text-accent hover:underline" data-testid="learn-training-legacy">{t("learn.cert.see")}</Link></p>}
    </section>
  );
}
