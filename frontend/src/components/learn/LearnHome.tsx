"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { loadAllRutas } from "@/lib/capacitacion/content";
import { flattenUnits, hasExam, resumeUnit, routeProgress } from "@/lib/capacitacion/logic";
import { useLearnProgress } from "@/lib/capacitacion/store";
import { RUTA_IDS, type Ruta, type RutaId } from "@/lib/capacitacion/types";
import { Bar, LearnShell, SignInCard, btnPrimary } from "./LearnShell";
import { Icon } from "../icons";

const LEVEL_NUM: Record<RutaId, number> = { empleado: 1, lider: 2, direccion: 3 };

export function LearnHome() {
  const { t } = useT();
  const { done, certs, training, ready, signedIn, loading } = useLearnProgress();
  const [rutas, setRutas] = useState<Record<RutaId, Ruta | null> | null>(null);
  useEffect(() => { void loadAllRutas().then(setRutas); }, []);

  return (
    <LearnShell>
      <section className="max-w-2xl">
        <p className="text-[12px] font-semibold uppercase tracking-wide text-accent">{t("learn.home.kicker")}</p>
        <h1 className="mt-1 text-[28px] font-semibold leading-tight tracking-tight sm:text-[34px]" data-testid="learn-home-title">{t("learn.home.title")}</h1>
        <p className="mt-3 text-[15px] leading-relaxed text-ink2">{t("learn.home.lead")}</p>
      </section>

      <section className="mt-8 grid gap-4 md:grid-cols-3" aria-label={t("learn.home.routes")}>
        {RUTA_IDS.map((id) => {
          const r = rutas?.[id] ?? null;
          const p = r && ready ? routeProgress(r, done) : null;
          const cert = certs.find((c) => c.cert === id);
          const resume = r ? resumeUnit(r, done) : null;
          const units = r ? flattenUnits(r).length : 0;
          const started = !!p && p.done > 0;
          return (
            <article key={id} data-testid={`learn-route-${id}`} className="flex flex-col rounded-[10px] border border-line bg-panel p-5 shadow-pop">
              <div className="flex items-center justify-between gap-2">
                <span className="rounded-full bg-accent-soft px-2.5 py-0.5 text-[11.5px] font-semibold text-accent">{t(`learn.level.${r?.nivel ?? (id === "empleado" ? "fundamentos" : id === "lider" ? "asociado" : "experto")}`)}</span>
                <span className="text-[11.5px] text-mute">{t("learn.level.n", { n: LEVEL_NUM[id] })}</span>
              </div>
              <h2 className="mt-3 text-[17px] font-semibold leading-snug text-ink">{r?.titulo ?? t(`learn.route.${id}.title`)}</h2>
              <p className="mt-1.5 text-[13.5px] leading-relaxed text-ink2">{r?.para_quien ?? t(`learn.route.${id}.for`)}</p>
              {r ? (
                <>
                  <p className="mt-3 text-[12.5px] text-mute">{hasExam(r) ? t("learn.route.facts", { hours: r.horas, modules: r.modulos.length, units }) : t("acad2.facts", { min: r.modulos.reduce((n, m) => n + m.unidades.reduce((k, u) => k + u.minutos, 0), 0), units })}</p>
                  <div className="mt-3">
                    {p && <><Bar pct={p.pct} label={t("learn.progress")} /><p className="mt-1.5 text-[12px] text-mute">{t("learn.progress.of", { done: p.done, total: p.total })}</p></>}
                  </div>
                  {hasExam(r) ? (
                    <p className="mt-3 flex items-center gap-1.5 text-[12.5px] text-ink2"><Icon name="flag" size={13} />{r.certificacion?.titulo}
                      {cert?.status === "passed" && <span className="ml-1 rounded-full bg-ok/10 px-2 py-0.5 text-[11px] font-semibold text-ok">{t("learn.cert.have")}</span>}</p>
                  ) : (
                    <p className="mt-3 flex items-center gap-1.5 text-[12.5px] text-ink2" data-testid="learn-route-training-status"><Icon name="flag" size={13} />{t("acad2.noexam")}
                      {training?.status === "completed" && <span className="ml-1 rounded-full bg-ok/10 px-2 py-0.5 text-[11px] font-semibold text-ok">{t("acad2.done.title")}</span>}
                      {training?.status === "review" && <span className="ml-1 rounded-full bg-warn/10 px-2 py-0.5 text-[11px] font-semibold text-warn">{t("acad2.review.badge")}</span>}</p>
                  )}
                  <div className="mt-auto flex flex-wrap gap-2 pt-5">
                    <Link href={started && resume ? `/capacitacion/${id}/${resume.modulo.id}/${resume.unidad.id}` : `/capacitacion/${id}`} className={btnPrimary} data-testid={`learn-route-${id}-go`}>
                      {started && resume ? t("learn.cta.continue") : t("learn.cta.start")}<Icon name="arrow" size={14} />
                    </Link>
                    {started && <Link href={`/capacitacion/${id}`} className="inline-flex min-h-11 items-center px-2 text-[13px] font-medium text-accent hover:underline">{t("learn.cta.seeRoute")}</Link>}
                  </div>
                </>
              ) : (
                <p className="mt-auto pt-5 text-[13px] font-medium text-mute" data-testid={`learn-route-${id}-soon`}>{rutas ? t("learn.soon") : " "}</p>
              )}
            </article>
          );
        })}
      </section>

      {!loading && !signedIn && <div className="mt-8"><SignInCard title={t("learn.home.signin.title")} body={t("learn.home.signin.body")} /></div>}

      <section className="mt-8 grid gap-3 sm:grid-cols-2">
        <Link href="/capacitacion/verificar" className="flex items-center gap-3 rounded-[10px] border border-line p-4 hover:bg-panel2" data-testid="learn-home-verify">
          <Icon name="check" size={18} /><span><b className="block text-[14px] text-ink">{t("learn.home.verify.title")}</b><span className="text-[13px] text-ink2">{t("learn.home.verify.body")}</span></span>
        </Link>
        {signedIn && (
          <Link href="/capacitacion/equipo" className="flex items-center gap-3 rounded-[10px] border border-line p-4 hover:bg-panel2" data-testid="learn-home-team">
            <Icon name="users" size={18} /><span><b className="block text-[14px] text-ink">{t("learn.nav.team")}</b><span className="text-[13px] text-ink2">{t("learn.home.team.body")}</span></span>
          </Link>
        )}
      </section>
    </LearnShell>
  );
}
