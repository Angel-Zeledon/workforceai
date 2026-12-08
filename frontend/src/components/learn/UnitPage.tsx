"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { isRutaId, loadRuta } from "@/lib/capacitacion/content";
import { flattenUnits, neighbors, unitKey } from "@/lib/capacitacion/logic";
import { useLearnProgress } from "@/lib/capacitacion/store";
import type { Bloque, Ruta } from "@/lib/capacitacion/types";
import { ErrorBox, LearnShell, Skeleton, btnGhost, btnPrimary } from "./LearnShell";
import { PracticeRunner } from "./PracticeRunner";
import { Icon } from "../icons";

function Blocks({ bloques }: { bloques: Bloque[] }) {
  return (
    <div className="mt-6 space-y-4">
      {bloques.map((b, i) => {
        if (b.tipo === "texto") return <p key={i} className="whitespace-pre-line text-[15.5px] leading-[1.75] text-ink">{b.texto}</p>;
        if (b.tipo === "pasos") return (
          <ol key={i} className="space-y-2.5">
            {b.items.map((s, k) => <li key={k} className="flex gap-3 text-[15px] leading-relaxed text-ink"><span aria-hidden className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-accent-soft text-[12px] font-semibold text-accent">{k + 1}</span><span>{s}</span></li>)}
          </ol>
        );
        return <aside key={i} className="rounded-[10px] border-l-4 border-accent bg-accent-soft px-4 py-3 text-[14.5px] leading-relaxed text-ink">{b.texto}</aside>;
      })}
    </div>
  );
}

export function UnitPage({ rutaId, moduloId, unidadId }: { rutaId: string; moduloId: string; unidadId: string }) {
  const { t } = useT();
  const { done, ready, mark } = useLearnProgress();
  const [ruta, setRuta] = useState<Ruta | null | undefined>(undefined);
  const [failed, setFailed] = useState<unknown>(null);
  const load = useCallback(() => {
    setFailed(null);
    if (!isRutaId(rutaId)) { setRuta(null); return; }
    loadRuta(rutaId).then(setRuta).catch(setFailed);
  }, [rutaId]);
  useEffect(load, [load]);
  // arriving at /…#practica scrolls to the check once the content is there
  useEffect(() => { if (ruta && window.location.hash === "#practica") document.getElementById("practica")?.scrollIntoView(); }, [ruta]);

  if (failed) return <LearnShell><ErrorBox error={failed} onRetry={load} /></LearnShell>;
  if (ruta === undefined) return <LearnShell width="max-w-3xl"><Skeleton /></LearnShell>;
  const flat = ruta ? flattenUnits(ruta) : [];
  const cur = flat.find((f) => f.modulo.id === moduloId && f.unidad.id === unidadId);
  const nb = ruta && cur ? neighbors(ruta, moduloId, unidadId) : null;
  if (!ruta || !cur || !nb) {
    return (
      <LearnShell width="max-w-3xl">
        <div className="max-w-xl rounded-[10px] border border-line bg-panel2 p-6" data-testid="learn-unit-missing">
          <h1 className="text-[20px] font-semibold">{t("learn.unit.missing")}</h1>
          <p className="mt-2 text-[14px] text-ink2">{t("learn.unit.missing.body")}</p>
          <Link href={ruta ? `/capacitacion/${ruta.id}` : "/capacitacion"} className={`${btnGhost} mt-4`}>{t("learn.back.route")}</Link>
        </div>
      </LearnShell>
    );
  }

  const { unidad: u, modulo: m } = cur;
  const key = unitKey(ruta.id, m.id, u.id);
  const isDone = done.has(key);
  const nextHref = nb.next ? `/capacitacion/${ruta.id}/${nb.next.modulo}/${nb.next.unidad}` : ruta.constancia ? `/capacitacion/${ruta.id}` : `/capacitacion/${ruta.id}/examen`;
  const nextLabel = nb.next ? t("learn.unit.next") : (ruta.constancia ? t("acad2.unit.toFinish") : t("learn.unit.toExam"));

  return (
    <LearnShell width="max-w-3xl">
      <nav aria-label={t("learn.crumbs")} className="flex flex-wrap gap-x-1.5 text-[12.5px] text-mute">
        <Link href="/capacitacion" className="hover:text-ink hover:underline">{t("learn.title")}</Link> /
        <Link href={`/capacitacion/${ruta.id}`} className="hover:text-ink hover:underline">{ruta.titulo}</Link> /
        <span className="text-ink2">{m.titulo}</span>
      </nav>
      <header className="mt-4">
        <p className="text-[12.5px] font-medium text-accent" data-testid="learn-unit-n">{t("learn.unit.n", { n: nb.n, m: nb.m })} · {t("learn.min", { n: u.minutos })} · {u.tipo === "app" ? t("learn.unit.type.app") : t("learn.unit.type.concept")}</p>
        <h1 className="mt-1.5 text-[26px] font-semibold leading-tight tracking-tight sm:text-[30px]" data-testid="learn-unit-title">{u.titulo}</h1>
      </header>

      {u.aprenderas.length > 0 && (
        <section className="mt-5 rounded-[10px] border border-line bg-panel2 p-4">
          <h2 className="text-[13px] font-semibold text-ink">{t("learn.unit.learn")}</h2>
          <ul className="mt-2 space-y-1.5">{u.aprenderas.map((a, i) => <li key={i} className="flex gap-2 text-[14px] text-ink2"><span className="mt-0.5 text-accent"><Icon name="check" size={14} /></span>{a}</li>)}</ul>
        </section>
      )}

      <Blocks bloques={u.bloques} />

      {u.en_la_app && (
        <section data-testid="learn-inapp" className="mt-8 rounded-[10px] border border-accent/30 bg-panel p-4 sm:p-5">
          <h2 className="text-[14px] font-semibold text-ink">{t("learn.unit.inapp")}</h2>
          <ol className="mt-3 space-y-2">{u.en_la_app.pasos.map((s, i) => <li key={i} className="flex gap-3 text-[14.5px] leading-relaxed text-ink"><span aria-hidden className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-accent text-[12px] font-semibold text-white">{i + 1}</span><span>{s}</span></li>)}</ol>
          <Link href={u.en_la_app.ruta} className={`${btnGhost} mt-4`}>{t("learn.unit.openScreen")}<Icon name="arrow" size={14} /></Link>
        </section>
      )}

      {u.errores && u.errores.length > 0 && (
        <section className="mt-6">
          <h2 className="text-[14px] font-semibold text-ink">{t("learn.unit.mistakes")}</h2>
          <ul className="mt-2 space-y-1.5">{u.errores.map((e, i) => <li key={i} className="flex gap-2 text-[14.5px] leading-relaxed text-ink2"><span aria-hidden className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-warn" />{e}</li>)}</ul>
        </section>
      )}

      <div className="mt-8 flex flex-wrap items-center gap-3 border-t border-line pt-5">
        <button type="button" disabled={!ready} onClick={() => void mark(key, !isDone)} aria-pressed={isDone} data-testid="learn-mark"
          className={isDone ? `${btnGhost} border-ok/40 text-ok` : btnPrimary}>
          <Icon name="check" size={15} />{isDone ? t("learn.unit.done") : t("learn.unit.mark")}
        </button>
        {isDone && <button type="button" onClick={() => void mark(key, false)} className="min-h-10 px-2 text-[13px] text-mute hover:text-ink hover:underline">{t("learn.unit.unmark")}</button>}
      </div>

      {nb.lastOfModule && m.practica.length > 0 && (
        <section id="practica" className="mt-10 scroll-mt-20" aria-label={t("learn.practice.title")}>
          <h2 className="text-[19px] font-semibold text-ink">{t("learn.practice.heading", { module: m.titulo })}</h2>
          <p className="mb-4 mt-1 text-[14px] text-ink2">{t("learn.practice.lead")}</p>
          <PracticeRunner shuffleKey={`${ruta.id}/${m.id}`} preguntas={m.practica} nextHref={nextHref} nextLabel={nextLabel} />
        </section>
      )}

      <nav className="mt-10 grid grid-cols-2 gap-3" aria-label={t("learn.unit.nav")}>
        {nb.prev ? <Link href={`/capacitacion/${ruta.id}/${nb.prev.modulo}/${nb.prev.unidad}`} className={`${btnGhost} justify-start`} data-testid="learn-prev"><Icon name="back" size={14} />{t("learn.unit.prev")}</Link> : <span />}
        <Link href={nextHref} className={`${btnPrimary} justify-end`} data-testid="learn-next">{nextLabel}<Icon name="arrow" size={14} /></Link>
      </nav>
    </LearnShell>
  );
}
