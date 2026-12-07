"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { isRight, neededToPass, scorePractice, shownOptions } from "@/lib/capacitacion/logic";
import type { Pregunta } from "@/lib/capacitacion/types";
import { Bar, btnGhost, btnPrimary } from "./LearnShell";

/**
 * The practice check at the end of a module: one question at a time, the options are shuffled (the first one in the
 * data is the right one), the answer is corrected at once and explained, and the whole check can be repeated.
 */
export function PracticeRunner({ shuffleKey, preguntas, nextHref, nextLabel }: { shuffleKey: string; preguntas: Pregunta[]; nextHref?: string; nextLabel?: string }) {
  const { t } = useT();
  const total = preguntas.length;
  const [qi, setQi] = useState(0);
  const [picks, setPicks] = useState<(number | null)[]>(() => preguntas.map(() => null));
  const [done, setDone] = useState(false);
  const head = useRef<HTMLHeadingElement>(null);
  const first = useRef(true);
  useEffect(() => { if (first.current) { first.current = false; return; } head.current?.focus({ preventScroll: false }); }, [qi, done]);

  const shown = useMemo(() => preguntas.map((p, i) => shownOptions(shuffleKey, i, p)), [preguntas, shuffleKey]);
  if (!total) return null;
  const restart = () => { setPicks(preguntas.map(() => null)); setQi(0); setDone(false); };

  if (done) {
    const s = scorePractice(picks);
    return (
      <div data-testid="practice-result" className="rounded-[10px] border border-line bg-panel p-5 sm:p-6">
        <h3 ref={head} tabIndex={-1} className="text-[17px] font-semibold text-ink outline-none">{t("learn.practice.result")}</h3>
        <p className="mt-2 text-[34px] font-semibold leading-none text-ink" data-testid="practice-score">{s.right} / {s.total}</p>
        <p className={`mt-2 text-[14px] font-medium ${s.passed ? "text-ok" : "text-ink2"}`}>{s.passed ? t("learn.practice.passed") : t("learn.practice.review", { need: neededToPass(total) })}</p>
        {s.missed.length > 0 && (
          <div className="mt-4">
            <h4 className="text-[13px] font-semibold text-ink">{t("learn.practice.missed")}</h4>
            <ul className="mt-2 space-y-3">
              {s.missed.map((i) => (
                <li key={i} className="rounded-[10px] border border-line p-3.5">
                  <b className="block text-[14px] text-ink">{preguntas[i].q}</b>
                  <p className="mt-1.5 text-[13.5px] text-ink">{t("learn.practice.right")} {preguntas[i].options[0]}</p>
                  <p className="mt-1 text-[13.5px] leading-relaxed text-ink2">{preguntas[i].why}</p>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="mt-5 flex flex-wrap gap-2">
          {nextHref && <a href={nextHref} className={btnPrimary}>{nextLabel}</a>}
          <button type="button" onClick={restart} className={btnGhost} data-testid="practice-retry">{t("learn.practice.retry")}</button>
        </div>
      </div>
    );
  }

  const q = preguntas[qi];
  const picked = picks[qi];
  const locked = picked !== null;
  return (
    <div data-testid="practice" className="rounded-[10px] border border-line bg-panel p-5 sm:p-6">
      <div className="flex items-center justify-between gap-3 text-[12.5px] text-mute"><span>{t("learn.practice.title")}</span><span>{t("learn.practice.qn", { n: qi + 1, total })}</span></div>
      <div className="mt-2"><Bar pct={Math.round(((qi + (locked ? 1 : 0)) / total) * 100)} label={t("learn.practice.title")} /></div>
      <h3 ref={head} tabIndex={-1} className="mt-4 text-[17px] font-semibold leading-snug text-ink outline-none">{q.q}</h3>
      <ul className="mt-4 grid gap-2.5">
        {shown[qi].map((o, pos) => {
          const right = locked && isRight(o.orig);
          const wrong = locked && o.orig === picked && !isRight(o.orig);
          return (
            <li key={o.orig}>
              <button type="button" aria-disabled={locked} aria-pressed={picked === o.orig} data-testid="practice-option" data-right={isRight(o.orig) ? "1" : "0"}
                onClick={() => { if (!locked) setPicks((p) => p.map((x, i) => (i === qi ? o.orig : x))); }}
                className={`flex min-h-12 w-full items-start gap-3 rounded-[10px] border px-3.5 py-3 text-left text-[14.5px] leading-relaxed transition-colors ${right ? "border-ok bg-ok/10 text-ink" : wrong ? "border-err bg-err/5 text-ink" : "border-line text-ink2 hover:border-accent/50 hover:bg-accent-soft"} ${locked ? "cursor-default" : ""}`}>
                <span aria-hidden className={`mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border text-[12px] font-semibold ${right ? "border-ok bg-ok text-white" : wrong ? "border-err bg-err text-white" : "border-line-strong text-mute"}`}>{right ? "✓" : wrong ? "✗" : String.fromCharCode(65 + pos)}</span>
                <span>{o.text}{right && <span className="sr-only"> {t("learn.practice.srRight")}</span>}{wrong && <span className="sr-only"> {t("learn.practice.srWrong")}</span>}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <div aria-live="polite">
        {locked && (
          <div data-testid="practice-feedback" className="mt-4 rounded-[10px] border border-line bg-panel2 p-4">
            <p className={`text-[14px] font-semibold ${isRight(picked) ? "text-ok" : "text-err"}`}>{isRight(picked) ? t("learn.practice.correct") : t("learn.practice.wrong")}</p>
            <p className="mt-1 text-[14px] leading-relaxed text-ink2">{q.why}</p>
          </div>
        )}
      </div>
      {locked && (
        <div className="mt-4">
          <button type="button" className={btnPrimary} data-testid="practice-next" onClick={() => { if (qi < total - 1) setQi(qi + 1); else setDone(true); }}>
            {qi < total - 1 ? t("learn.practice.next") : t("learn.practice.finish")}
          </button>
        </div>
      )}
    </div>
  );
}
