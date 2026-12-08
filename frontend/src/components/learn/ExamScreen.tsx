"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { academyApi, getServerOffset } from "@/lib/capacitacion/api";
import { isRutaId, loadRuta } from "@/lib/capacitacion/content";
import { answeredCount, examGate, fmtClock, mergeAnswers, remainingMs } from "@/lib/capacitacion/logic";
import { useLearnAuth } from "@/lib/capacitacion/store";
import type { CertInfo, CertState, Exam, ExamResult, Ruta } from "@/lib/capacitacion/types";
import { ErrorBox, LearnShell, Skeleton, SignInCard, btnGhost, btnPrimary, fmtDate } from "./LearnShell";
import { Bar } from "./LearnShell";
import { Icon } from "../icons";

const draftKey = (id: string) => `wf.learn.exam.${id}`;
const readDraft = (id: string): (number | null)[] | null => { try { const a = JSON.parse(localStorage.getItem(draftKey(id)) || "null"); return Array.isArray(a) ? a : null; } catch { return null; } };
const writeDraft = (id: string, a: (number | null)[]) => { try { localStorage.setItem(draftKey(id), JSON.stringify(a)); } catch { /* private mode */ } };
const dropDraft = (id: string) => { try { localStorage.removeItem(draftKey(id)); } catch { /* private mode */ } };

type Phase = "loading" | "intro" | "running" | "result";
const DEFAULTS = { questions: 30, minutes: 60, pass: 24 };

export function ExamScreen({ rutaId }: { rutaId: string }) {
  const { t } = useT();
  const { signedIn, loading } = useLearnAuth();
  const [ruta, setRuta] = useState<Ruta | null | undefined>(undefined);
  const [info, setInfo] = useState<CertInfo | null>(null);
  const [cert, setCert] = useState<CertState | undefined>(undefined);
  const [phase, setPhase] = useState<Phase>("loading");
  const [error, setError] = useState<unknown>(null);
  const [starting, setStarting] = useState(false);
  const [exam, setExam] = useState<Exam | null>(null);
  const [result, setResult] = useState<ExamResult | null>(null);
  const [wait, setWait] = useState<string | null>(null);

  const loadIntro = useCallback(async () => {
    setError(null);
    try {
      const [r, list, me] = await Promise.all([loadRuta(rutaId), academyApi.certifications().catch(() => [] as CertInfo[]), academyApi.me()]);
      setRuta(r); setInfo(list.find((c) => c.id === rutaId) ?? null); setCert(me.certs.find((c) => c.cert === rutaId)); setPhase("intro");
    } catch (e) { setError(e); setPhase("intro"); }
  }, [rutaId]);

  useEffect(() => { if (!isRutaId(rutaId)) setRuta(null); else loadRuta(rutaId).then(setRuta).catch(() => setRuta(null)); }, [rutaId]);
  useEffect(() => { if (!loading && signedIn) void loadIntro(); }, [loading, signedIn, loadIntro]);

  const start = async () => {
    setStarting(true); setError(null);
    try { const e = await academyApi.startExam(rutaId); setExam(e); setPhase("running"); }
    catch (e) {
      const x = e as { status?: number; retry_at?: string };
      if (x.status === 429 && x.retry_at) setWait(x.retry_at);
      else if (x.status === 409) await loadIntro();
      else setError(e);
    } finally { setStarting(false); }
  };

  if (rutaId === "empleado") { // the employee route has no exam any more: it ends in a completion record
    return <LearnShell width="max-w-3xl"><div data-testid="exam-retired" className="rounded-[10px] border border-line bg-panel2 p-6"><h1 className="text-[20px] font-semibold">{t("acad2.noexam.title")}</h1><p className="mt-2 text-[14px] text-ink2">{t("acad2.noexam.body")}</p><Link href="/capacitacion/empleado" className={`${btnPrimary} mt-4`}>{t("acad2.noexam.go")}</Link></div></LearnShell>;
  }
  if (!isRutaId(rutaId) || ruta === null) {
    return <LearnShell width="max-w-3xl"><div className="rounded-[10px] border border-line bg-panel2 p-6"><h1 className="text-[20px] font-semibold">{t("learn.route.missing")}</h1><p className="mt-2 text-[14px] text-ink2">{t("learn.route.missing.body")}</p><Link href="/capacitacion" className={`${btnGhost} mt-4`}>{t("learn.back.home")}</Link></div></LearnShell>;
  }
  if (loading || ruta === undefined) return <LearnShell width="max-w-3xl"><Skeleton /></LearnShell>;
  if (!signedIn) return <LearnShell width="max-w-3xl"><h1 className="mb-4 text-[24px] font-semibold">{t("learn.exam.title")}</h1><SignInCard title={t("learn.exam.signin.title")} body={t("learn.exam.signin.body")} /></LearnShell>;

  if (phase === "running" && exam) {
    return <LearnShell width="max-w-3xl"><Running exam={exam} onResult={(r) => { dropDraft(exam.id); setResult(r); setPhase("result"); }} /></LearnShell>;
  }
  if (phase === "result" && result) return <LearnShell width="max-w-3xl"><Result result={result} ruta={ruta} onAgain={() => void loadIntro()} /></LearnShell>;

  const ci = { ...DEFAULTS, ...(info ?? {}) };
  const gate = examGate(cert, Date.now());
  const until = wait ?? (gate.kind === "wait" ? gate.until : null);
  return (
    <LearnShell width="max-w-3xl">
      <nav className="text-[12.5px] text-mute"><Link href={`/capacitacion/${rutaId}`} className="hover:text-ink hover:underline">{ruta.titulo}</Link> / <span className="text-ink2">{t("learn.exam.title")}</span></nav>
      <h1 className="mt-3 text-[26px] font-semibold leading-tight tracking-tight" data-testid="exam-title">{ruta.certificacion?.titulo ?? ruta.titulo}</h1>
      <p className="mt-2 text-[15px] text-ink2">{t("learn.exam.lead")}</p>
      {phase === "loading" ? <div className="mt-6"><Skeleton /></div> : (
        <>
          <ul className="mt-6 grid gap-3 sm:grid-cols-3" data-testid="exam-rules">
            {[[t("learn.exam.rule.q", { q: ci.questions }), t("learn.exam.rule.points")], [t("learn.exam.rule.time", { min: ci.minutes }), t("learn.exam.rule.clock")], [t("learn.exam.rule.pass", { pass: ci.pass, q: ci.questions }), t("learn.exam.rule.retry")]].map(([a, b], i) => (
              <li key={i} className="rounded-[10px] border border-line p-4"><b className="block text-[15px] text-ink">{a}</b><span className="mt-1 block text-[13px] text-ink2">{b}</span></li>
            ))}
          </ul>
          <ul className="mt-5 space-y-2 text-[14px] text-ink2">
            <li className="flex gap-2"><Icon name="check" size={14} />{t("learn.exam.note.save")}</li>
            <li className="flex gap-2"><Icon name="check" size={14} />{t("learn.exam.note.timeout")}</li>
            <li className="flex gap-2"><Icon name="check" size={14} />{t("learn.exam.note.noHelp")}</li>
          </ul>
          {error != null && <div className="mt-5"><ErrorBox error={error} onRetry={() => void loadIntro()} /></div>}
          {gate.kind === "passed" && cert?.code ? (
            <div className="mt-6 rounded-[10px] border border-ok/30 bg-ok/5 p-4"><p className="text-[14px] font-semibold text-ink">{t("learn.exam.already")}</p>
              <Link href={`/capacitacion/certificado/${cert.code}`} className={`${btnPrimary} mt-3`}>{t("learn.cert.see")}</Link></div>
          ) : until ? (
            <div data-testid="exam-wait" className="mt-6 rounded-[10px] border border-line bg-panel2 p-4"><p className="text-[14px] font-semibold text-ink">{t("learn.exam.wait.title")}</p><p className="mt-1 text-[14px] text-ink2">{t("learn.exam.wait.body", { date: fmtDate(until) })}</p></div>
          ) : (
            <div className="mt-6 flex flex-wrap gap-2">
              <button type="button" onClick={() => void start()} disabled={starting || error != null} className={btnPrimary} data-testid="exam-start">
                {starting ? t("learn.exam.starting") : gate.kind === "resume" ? t("learn.exam.resume") : t("learn.exam.start")}<Icon name="arrow" size={14} />
              </button>
              <Link href={`/capacitacion/${rutaId}`} className={btnGhost}>{t("learn.back.route")}</Link>
            </div>
          )}
        </>
      )}
    </LearnShell>
  );
}

/** The exam itself: one question at a time, a clock that follows the server, answers saved as they are marked. */
function Running({ exam, onResult }: { exam: Exam; onResult: (r: ExamResult) => void }) {
  const { t } = useT();
  const total = exam.questions.length;
  const [answers, setAnswers] = useState<(number | null)[]>(() => mergeAnswers(exam.answers, readDraft(exam.id), exam.questions));
  const [idx, setIdx] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const [saveState, setSaveState] = useState<"saved" | "saving" | "offline">("saved");
  const [confirming, setConfirming] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const answersRef = useRef(answers);
  answersRef.current = answers;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sent = useRef(false);

  useEffect(() => { const i = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(i); }, []);
  const left = remainingMs(exam.ends_at, now, getServerOffset());

  const flush = useCallback(async () => {
    if (timer.current) { clearTimeout(timer.current); timer.current = null; }
    setSaveState("saving");
    try { await academyApi.saveAnswers(exam.id, answersRef.current); setSaveState("saved"); } catch { setSaveState("offline"); }
  }, [exam.id]);

  const pick = (qi: number, oi: number) => {
    const next = answers.map((a, i) => (i === qi ? oi : a));
    setAnswers(next); answersRef.current = next;
    writeDraft(exam.id, next);
    setSaveState("saving");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => { void flush(); }, 500);
  };
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  // a draft that was only in this browser goes up as soon as the exam opens
  useEffect(() => { if (answeredCount(answers) > answeredCount(exam.answers)) void flush(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const submit = useCallback(async () => {
    if (sent.current) return;
    sent.current = true; setSending(true); setError(null);
    try { onResult(await academyApi.submit(exam.id, answersRef.current)); }
    catch (e) { sent.current = false; setError(e); setConfirming(true); }
    finally { setSending(false); }
  }, [exam.id, onResult]);
  // time is up: the server corrects with what is saved; sending it too closes the exam for good
  useEffect(() => { if (left <= 0) void submit(); }, [left, submit]);

  const q = exam.questions[idx];
  const answered = answeredCount(answers);
  const low = left < 5 * 60_000;
  return (
    <div data-testid="exam-running">
      <div className="sticky top-0 z-20 sm:top-[57px] -mx-4 border-b border-line bg-panel/95 px-4 py-2.5 backdrop-blur">
        <div className="flex items-center justify-between gap-3">
          <span className="text-[13px] text-ink2" data-testid="exam-progress">{t("learn.exam.answered", { n: answered, total })}</span>
          <span className={`font-mono text-[18px] font-semibold tabular-nums ${low ? "text-err" : "text-ink"}`} role="timer" aria-label={t("learn.exam.timeLeft")} data-testid="exam-clock">{fmtClock(left)}</span>
        </div>
        <div className="mt-2"><Bar pct={Math.round((answered / total) * 100)} label={t("learn.exam.progress")} /></div>
      </div>

      <p className="mt-5 text-[12.5px] text-mute">{t("learn.exam.qn", { n: idx + 1, total })} · {t("learn.exam.point")}</p>
      <h2 className="mt-1.5 text-[18px] font-semibold leading-snug text-ink" data-testid="exam-question">{q.q}</h2>
      <ul className="mt-4 grid gap-2.5" role="radiogroup" aria-label={q.q}>
        {q.options.map((o, oi) => {
          const on = answers[idx] === oi;
          return (
            <li key={oi}>
              <button type="button" role="radio" aria-checked={on} onClick={() => pick(idx, oi)} data-testid="exam-option"
                className={`flex min-h-12 w-full items-start gap-3 rounded-[10px] border px-3.5 py-3 text-left text-[14.5px] leading-relaxed transition-colors ${on ? "border-accent bg-accent-soft text-ink" : "border-line text-ink2 hover:border-accent/50 hover:bg-panel2"}`}>
                <span aria-hidden className={`mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border text-[12px] font-semibold ${on ? "border-accent bg-accent text-white" : "border-line-strong text-mute"}`}>{String.fromCharCode(65 + oi)}</span>
                <span>{o}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <p className={`mt-3 text-[12px] ${saveState === "offline" ? "text-warn" : "text-mute"}`} aria-live="polite" data-testid="exam-save">
        {saveState === "saved" ? t("learn.exam.saved") : saveState === "saving" ? t("learn.exam.saving") : t("learn.exam.offline")}
        {saveState === "offline" && <button type="button" onClick={() => void flush()} className="ml-2 font-medium underline">{t("err.retry")}</button>}
      </p>

      <div className="mt-5 grid grid-cols-2 gap-3">
        <button type="button" className={`${btnGhost} justify-start`} disabled={idx === 0} onClick={() => setIdx(idx - 1)} data-testid="exam-prev"><Icon name="back" size={14} />{t("learn.unit.prev")}</button>
        {idx < total - 1
          ? <button type="button" className={`${btnPrimary} justify-end`} onClick={() => setIdx(idx + 1)} data-testid="exam-next">{t("learn.unit.next")}<Icon name="arrow" size={14} /></button>
          : <button type="button" className={`${btnPrimary} justify-end`} onClick={() => setConfirming(true)} data-testid="exam-finish">{t("learn.exam.finish")}</button>}
      </div>

      <nav className="mt-6" aria-label={t("learn.exam.map")}>
        <p className="text-[12.5px] font-medium text-ink2">{t("learn.exam.map")}</p>
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {exam.questions.map((_, i) => (
            <li key={i}><button type="button" onClick={() => setIdx(i)} aria-label={t("learn.exam.qn", { n: i + 1, total })} aria-current={i === idx ? "true" : undefined}
              className={`grid h-10 w-10 place-items-center rounded-md border text-[13px] font-medium ${i === idx ? "border-accent bg-accent text-white" : answers[i] !== null ? "border-accent/40 bg-accent-soft text-accent" : "border-line text-ink2 hover:bg-panel2"}`}>{i + 1}</button></li>
          ))}
        </ul>
      </nav>
      <div className="mt-5 text-right"><button type="button" onClick={() => setConfirming(true)} className="min-h-10 text-[13px] font-medium text-accent hover:underline" data-testid="exam-send">{t("learn.exam.finish")}</button></div>

      {confirming && (
        <div role="dialog" aria-modal="true" aria-label={t("learn.exam.confirm.title")} data-testid="exam-confirm" className="fixed inset-0 z-[90] flex items-center justify-center p-4">
          <button type="button" aria-label={t("common.close")} className="absolute inset-0 bg-navy/40" onClick={() => { if (!sending) setConfirming(false); }} />
          <div className="relative w-full max-w-md rounded-[10px] border border-line bg-panel p-5 shadow-float">
            <h2 className="text-[17px] font-semibold text-ink">{t("learn.exam.confirm.title")}</h2>
            <p className="mt-2 text-[14px] leading-relaxed text-ink2">{answered < total ? t("learn.exam.confirm.missing", { n: total - answered }) : t("learn.exam.confirm.all")} {t("learn.exam.confirm.final")}</p>
            {error != null && <div className="mt-3"><ErrorBox error={error} /></div>}
            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <button type="button" className={btnGhost} disabled={sending} onClick={() => setConfirming(false)}>{t("learn.exam.confirm.back")}</button>
              <button type="button" className={btnPrimary} disabled={sending} onClick={() => void submit()} data-testid="exam-confirm-send">{sending ? t("learn.exam.sending") : t("learn.exam.confirm.send")}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Result({ result, ruta, onAgain }: { result: ExamResult; ruta: Ruta; onAgain: () => void }) {
  const { t } = useT();
  const titles = useMemo(() => Object.fromEntries(ruta.modulos.map((m) => [m.id, m.titulo])), [ruta]);
  return (
    <div data-testid="exam-result">
      <p className={`text-[12px] font-semibold uppercase tracking-wide ${result.passed ? "text-ok" : "text-ink2"}`}>{result.passed ? t("learn.result.passed") : t("learn.result.failed")}</p>
      <h1 className="mt-1 text-[26px] font-semibold tracking-tight">{result.passed ? t("learn.result.passed.title") : t("learn.result.failed.title")}</h1>
      <p className="mt-4 text-[44px] font-semibold leading-none" data-testid="exam-score">{result.score} <span className="text-[24px] text-mute">/ {result.total}</span></p>
      <p className="mt-2 text-[14px] text-ink2">{t("learn.result.need", { pass: result.pass, total: result.total })}</p>
      <section className="mt-6">
        <h2 className="text-[15px] font-semibold text-ink">{t("learn.result.byModule")}</h2>
        <ul className="mt-3 space-y-3">
          {result.by_module.map((m) => (
            <li key={m.module}><div className="flex items-baseline justify-between gap-3 text-[13.5px]"><span className="text-ink">{titles[m.module] ?? m.module}</span><span className="shrink-0 text-ink2">{m.right} / {m.total}</span></div>
              <div className="mt-1"><Bar pct={m.total ? Math.round((m.right / m.total) * 100) : 0} label={titles[m.module] ?? m.module} /></div></li>
          ))}
        </ul>
        {!result.passed && <p className="mt-3 text-[13px] text-ink2">{t("learn.result.review")}</p>}
      </section>
      <div className="mt-6 flex flex-wrap gap-2">
        {result.passed && result.code && <Link href={`/capacitacion/certificado/${result.code}`} className={btnPrimary} data-testid="exam-cert">{t("learn.cert.see")}<Icon name="arrow" size={14} /></Link>}
        {!result.passed && <Link href={`/capacitacion/${ruta.id}`} className={btnPrimary}>{t("learn.result.study")}</Link>}
        <button type="button" className={btnGhost} onClick={onAgain}>{t("learn.result.close")}</button>
      </div>
      {!result.passed && result.retry_at && <p className="mt-4 text-[13.5px] text-ink2">{t("learn.exam.wait.body", { date: fmtDate(result.retry_at) })}</p>}
    </div>
  );
}
