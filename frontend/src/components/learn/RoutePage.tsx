"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { academyApi } from "@/lib/capacitacion/api";
import { isRutaId, loadRuta } from "@/lib/capacitacion/content";
import { examGate, hasExam, moduleProgress, resumeUnit, routeProgress, unitKey } from "@/lib/capacitacion/logic";
import { useLearnProgress } from "@/lib/capacitacion/store";
import type { CertInfo, Ruta } from "@/lib/capacitacion/types";
import { TrainingBlock } from "./TrainingBlock";
import { Bar, ErrorBox, LearnShell, Skeleton, btnGhost, btnPrimary, fmtDate } from "./LearnShell";
import { Icon } from "../icons";

const DEFAULT_CERT: Omit<CertInfo, "id" | "title" | "level"> = { questions: 30, minutes: 60, pass: 24 };

export function RoutePage({ rutaId }: { rutaId: string }) {
  const { t } = useT();
  const { done, certs, ready } = useLearnProgress();
  const [ruta, setRuta] = useState<Ruta | null | undefined>(undefined);
  const [info, setInfo] = useState<CertInfo | null>(null);
  const [failed, setFailed] = useState<unknown>(null);

  const load = useCallback(() => {
    setFailed(null);
    if (!isRutaId(rutaId)) { setRuta(null); return; }
    loadRuta(rutaId).then(setRuta).catch((e) => setFailed(e));
  }, [rutaId]);
  useEffect(load, [load]);
  useEffect(() => { academyApi.certifications().then((l) => setInfo(l.find((c) => c.id === rutaId) ?? null)).catch(() => setInfo(null)); }, [rutaId]);

  if (failed) return <LearnShell><ErrorBox error={failed} onRetry={load} /></LearnShell>;
  if (ruta === undefined) return <LearnShell><Skeleton /></LearnShell>;
  if (ruta === null) {
    return (
      <LearnShell>
        <div data-testid="learn-route-soon" className="max-w-xl rounded-[10px] border border-line bg-panel2 p-6">
          <h1 className="text-[22px] font-semibold">{isRutaId(rutaId) ? t(`learn.route.${rutaId}.title`) : t("learn.route.missing")}</h1>
          <p className="mt-2 text-[14px] text-ink2">{isRutaId(rutaId) ? t("learn.soon.body") : t("learn.route.missing.body")}</p>
          <Link href="/capacitacion" className={`${btnGhost} mt-4`}>{t("learn.back.home")}</Link>
        </div>
      </LearnShell>
    );
  }

  const p = routeProgress(ruta, done);
  const resume = resumeUnit(ruta, done);
  const cert = certs.find((c) => c.cert === ruta.id);
  const gate = examGate(cert, Date.now());
  const ci = { ...DEFAULT_CERT, ...(info ?? {}) };
  const first = ruta.modulos[0].unidades[0];

  return (
    <LearnShell>
      <nav aria-label={t("learn.crumbs")} className="text-[12.5px] text-mute"><Link href="/capacitacion" className="hover:text-ink hover:underline">{t("learn.title")}</Link> / <span className="text-ink2">{ruta.titulo}</span></nav>
      <header className="mt-3 max-w-2xl">
        <span className="rounded-full bg-accent-soft px-2.5 py-0.5 text-[11.5px] font-semibold text-accent">{t(`learn.level.${ruta.nivel}`)}</span>
        <h1 className="mt-3 text-[26px] font-semibold leading-tight tracking-tight sm:text-[32px]" data-testid="learn-route-title">{ruta.titulo}</h1>
        <p className="mt-3 text-[15px] leading-relaxed text-ink2">{ruta.resumen}</p>
        <p className="mt-2 text-[13px] text-mute">{hasExam(ruta) ? t("learn.route.facts", { hours: ruta.horas, modules: ruta.modulos.length, units: p.total }) : t("acad2.facts", { min: p.minutesTotal, units: p.total })}</p>
      </header>

      <div className="mt-5 max-w-2xl rounded-[10px] border border-line p-4">
        <div className="flex items-center justify-between gap-3 text-[13px]"><span className="font-medium text-ink">{t("learn.progress")}</span><span className="text-mute">{ready ? t("learn.progress.of", { done: p.done, total: p.total }) : ""}</span></div>
        <div className="mt-2"><Bar pct={ready ? p.pct : 0} label={t("learn.progress")} /></div>
        {ready && p.done > 0 && p.minutesLeft > 0 && <p className="mt-2 text-[12.5px] text-mute">{t("learn.progress.left", { min: p.minutesLeft })}</p>}
        <Link href={`/capacitacion/${ruta.id}/${(resume ? resume.modulo : ruta.modulos[0]).id}/${(resume ? resume.unidad : first).id}`} className={`${btnPrimary} mt-4`} data-testid="learn-route-go">
          {p.done === 0 ? t("learn.cta.start") : resume ? t("learn.cta.continue") : t("learn.cta.review")}<Icon name="arrow" size={14} />
        </Link>
      </div>

      <div className="mt-8 grid gap-6 md:grid-cols-2">
        <section><h2 className="text-[15px] font-semibold text-ink">{t("learn.route.for")}</h2><p className="mt-2 text-[14px] leading-relaxed text-ink2">{ruta.para_quien}</p></section>
        <section><h2 className="text-[15px] font-semibold text-ink">{t("learn.route.learn")}</h2>
          <ul className="mt-2 space-y-1.5">{ruta.objetivos.map((o, i) => <li key={i} className="flex gap-2 text-[14px] leading-relaxed text-ink2"><span className="mt-1 text-accent"><Icon name="check" size={14} /></span>{o}</li>)}</ul>
        </section>
      </div>

      <section className="mt-10" aria-label={t("learn.route.modules")}>
        <h2 className="text-[18px] font-semibold text-ink">{t("learn.route.modules")}</h2>
        <ol className="mt-4 space-y-4">
          {ruta.modulos.map((m, mi) => {
            const mp = moduleProgress(ruta, m.id, done);
            const last = m.unidades[m.unidades.length - 1];
            return (
              <li key={m.id} data-testid={`learn-module-${m.id}`} className="rounded-[10px] border border-line bg-panel">
                <div className="p-4 sm:p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div><p className="text-[12px] font-semibold text-accent">{t("learn.module.n", { n: mi + 1 })}</p><h3 className="mt-0.5 text-[16px] font-semibold text-ink">{m.titulo}</h3></div>
                    <span className="shrink-0 text-[12px] text-mute">{ready ? t("learn.progress.of", { done: mp.done, total: mp.total }) : ""}</span>
                  </div>
                  <p className="mt-1.5 text-[13.5px] leading-relaxed text-ink2">{m.descripcion}</p>
                </div>
                <ul className="divide-y divide-line border-t border-line">
                  {m.unidades.map((u) => {
                    const isDone = done.has(unitKey(ruta.id, m.id, u.id));
                    return (
                      <li key={u.id}>
                        <Link href={`/capacitacion/${ruta.id}/${m.id}/${u.id}`} className="flex min-h-12 items-center gap-3 px-4 py-2.5 hover:bg-panel2 sm:px-5" data-testid={`learn-unit-${u.id}`}>
                          <span aria-hidden className={`grid h-5 w-5 shrink-0 place-items-center rounded-full border ${isDone ? "border-ok bg-ok text-white" : "border-line-strong text-transparent"}`}><Icon name="check" size={12} strokeWidth={2.5} /></span>
                          <span className="min-w-0 flex-1"><span className="block text-[14px] text-ink">{u.titulo}</span>
                            <span className="block text-[12px] text-mute">{u.tipo === "app" ? t("learn.unit.type.app") : t("learn.unit.type.concept")} · {t("learn.min", { n: u.minutos })}{isDone ? ` · ${t("learn.unit.done")}` : ""}</span></span>
                          <Icon name="chevron" size={14} />
                        </Link>
                      </li>
                    );
                  })}
                  <li>
                    <Link href={`/capacitacion/${ruta.id}/${m.id}/${last.id}#practica`} className="flex min-h-12 items-center gap-3 bg-panel2/60 px-4 py-2.5 text-[13.5px] font-medium text-accent hover:bg-panel2 sm:px-5">
                      <Icon name="checkbox" size={16} />{t("learn.practice.link", { n: m.practica.length })}
                    </Link>
                  </li>
                </ul>
              </li>
            );
          })}
        </ol>
      </section>

      {!hasExam(ruta) ? <TrainingBlock ruta={ruta} legacyCode={cert?.status === "passed" ? cert.code : undefined} /> : (
      <section data-testid="learn-cert-block" className="mt-10 rounded-[10px] border border-accent/30 bg-accent-soft p-5 sm:p-6">
        <p className="text-[12px] font-semibold uppercase tracking-wide text-accent">{t("learn.cert.kicker")}</p>
        <h2 className="mt-1 text-[19px] font-semibold text-ink">{ruta.certificacion?.titulo}</h2>
        <p className="mt-2 text-[14px] leading-relaxed text-ink2">{t("learn.cert.rules", { q: ci.questions, min: ci.minutes, pass: ci.pass })}</p>
        {ruta.id !== "empleado" && <p className="mt-1 text-[13px] text-ink2">{t("learn.cert.recommend")}</p>}
        {gate.kind === "wait" && <p className="mt-2 text-[13px] font-medium text-ink">{t("learn.cert.wait", { date: fmtDate(gate.until) })}</p>}
        <div className="mt-4 flex flex-wrap gap-2">
          {gate.kind === "passed" && cert?.code
            ? <Link href={`/capacitacion/certificado/${cert.code}`} className={btnPrimary} data-testid="learn-cert-see">{t("learn.cert.see")}</Link>
            : <Link href={`/capacitacion/${ruta.id}/examen`} className={btnPrimary} data-testid="learn-cert-exam">{gate.kind === "resume" ? t("learn.exam.resume") : t("learn.cert.take")}<Icon name="arrow" size={14} /></Link>}
        </div>
      </section>
      )}
    </LearnShell>
  );
}
