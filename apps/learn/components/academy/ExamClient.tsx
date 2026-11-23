'use client';

/**
 * The certification exam (/training/exam/, /capacitacion/examen/). Steps:
 * name + email -> the 6-digit code -> the rules -> the exam, one question at
 * a time -> the result. No course progress is read or needed anywhere here.
 *
 * Nothing a candidate answers is lost: every change is kept in this browser
 * and saved on the server, the countdown runs on the server's clock, and an
 * exam whose time runs out is graded with what was saved. The API never says
 * which question was wrong, and neither does this page.
 */
import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Award, ChevronRight, LoaderCircle, Timer, TriangleAlert } from 'lucide-react';

import { CertificateActions } from '@/components/academy/CertificateActions';
import { EmailCodeForm } from '@/components/academy/EmailCodeForm';
import {
  api,
  clearSession,
  examFacts,
  formatDate,
  isAcademyError,
  signOut,
  useAcademySession,
  useApiCourse,
  waitLabel,
  type AcademyError,
  type Attempt,
  type AttemptState,
  type Certificate,
  type ExamResult,
  type ExamStatus,
} from '@/lib/academy';
import { ta, type AcademyDict } from '@/lib/academy-i18n';
import { catalogHref, lessonHref, stepHref, type CourseView } from '@/lib/course-links';
import { fmt, type Locale } from '@/lib/i18n';

const card = 'rounded-[14px] border border-line bg-surface';
const primaryBtn =
  'inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60';
const ghostBtn =
  'inline-flex items-center gap-1.5 rounded-[9px] border border-line bg-surface px-4 py-2 text-sm font-medium text-ink-800 hover:border-ink-300 disabled:cursor-not-allowed disabled:opacity-50';
const errorBox = 'rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700';
const DRAFT_PREFIX = 'mlflow-learn:academy-exam:';
const SAVE_RETRY_MS = 5000;

type Answers = Record<string, string[]>;

function loadDraft(id: string): Answers {
  try {
    const raw = window.localStorage.getItem(DRAFT_PREFIX + id);
    const v: unknown = raw ? JSON.parse(raw) : {};
    return v && typeof v === 'object' && !Array.isArray(v) ? (v as Answers) : {};
  } catch {
    return {};
  }
}

function saveDraft(id: string, answers: Answers) {
  try {
    window.localStorage.setItem(DRAFT_PREFIX + id, JSON.stringify(answers));
  } catch {
    // best effort: answers stay in memory
  }
}

function clearDraft(id: string) {
  try {
    window.localStorage.removeItem(DRAFT_PREFIX + id);
  } catch {
    // ignore
  }
}

function errorMessage(e: unknown, a: AcademyDict): string {
  if (!isAcademyError(e)) return a.errorGeneric;
  if (e.status === 0) return a.errorNetwork;
  if (e.code === 'already_certified') return a.alreadyCertified;
  if (e.code === 'attempts_exhausted') return a.waitTitle;
  if (e.code === 'attempt_expired') return a.attemptExpired;
  if (e.code === 'already_submitted') return a.alreadySubmitted;
  if (e.code === 'email_unavailable') return a.emailUnavailable;
  if (e.status === 429) return fmt(a.errorRateLimit, { wait: waitLabel(e.retryAfter ?? 60) });
  return a.errorGeneric;
}

function clock(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

function CertificateBox({ cert, email, locale }: { cert: Certificate; email?: string; locale: Locale }) {
  const a = ta(locale);
  return (
    <div className="mt-5 rounded-[12px] border border-emerald-200 bg-emerald-50/40 p-4">
      <p className="flex items-center gap-2 text-sm text-ink-700">
        <Award className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden />
        <span>
          {a.certificateCode}: <span className="font-mono font-semibold text-ink-900">{cert.code}</span>
        </span>
      </p>
      {email && <p className="mt-1 break-words text-sm text-ink-600">{fmt(a.passedMail, { email })}</p>}
      <div className="mt-4">
        <CertificateActions code={cert.code} locale={locale} />
      </div>
    </div>
  );
}

/** Title, score, score by topic, what to review, next attempt or certificate. */
function ResultView({
  result,
  status,
  course,
  locale,
  lessonTitles,
  email,
}: {
  result: ExamResult;
  status: ExamStatus | null;
  course: CourseView;
  locale: Locale;
  lessonTitles: Record<string, string>;
  email: string;
}) {
  const a = ta(locale);
  const headRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headRef.current?.focus({ preventScroll: true }), []);
  const steps = course.modules.flatMap((m) => m.steps);
  const reviewSteps = result.review.steps.map((k) => steps.find((s) => s.key === k)).filter((s) => s !== undefined);
  const cert = result.certificate ?? status?.certificate ?? null;
  const needed = Math.ceil(result.total * result.pass_score - 1e-9);
  return (
    <section className={`${card} p-5 sm:p-6`} aria-labelledby="exam-result">
      <h2 id="exam-result" ref={headRef} tabIndex={-1} className="text-xl font-semibold text-ink-900 focus:outline-none">
        {result.passed ? a.passedTitle : a.failedTitle}
      </h2>
      {result.status === 'expired' && <p className="mt-1 text-sm text-ink-600">{a.attemptExpired}</p>}
      <p className={`mt-2 text-4xl font-semibold tabular-nums tracking-tight ${result.passed ? 'text-emerald-700' : 'text-ink-900'}`}>
        {result.correct} / {result.total}
      </p>
      <p className="mt-1 text-sm text-ink-600">{fmt(a.scoreLine, { c: result.correct, t: result.total, n: needed })}</p>

      {result.passed && cert && <CertificateBox cert={cert} email={email} locale={locale} />}

      {!result.passed && status?.next_attempt_at && (
        <p className="mt-4 text-sm font-medium text-ink-900">{fmt(a.nextAttemptAt, { time: formatDate(status.next_attempt_at, locale, true) })}</p>
      )}

      {result.by_module.length > 0 && (
        <div className="mt-6 max-w-lg">
          <h3 className="text-sm font-semibold text-ink-900">{a.byModule}</h3>
          <ul className="mt-2 divide-y divide-line text-sm">
            {result.by_module.map((m) => (
              <li key={m.module} className="flex items-baseline justify-between gap-4 py-1.5">
                <span className="min-w-0 text-ink-700">{course.modules.find((x) => x.id === m.module)?.title ?? m.module}</span>
                <span className="shrink-0 font-semibold tabular-nums text-ink-900">
                  {m.correct}/{m.total}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {!result.passed && (
        <>
          <p className="mt-3 text-sm text-ink-500">{a.byModuleNote}</p>
          {(reviewSteps.length > 0 || result.review.lessons.length > 0) && (
            <details className="mt-4 border-t border-line pt-4">
              <summary className="cursor-pointer text-sm font-semibold text-ink-900">{a.reviewTitle}</summary>
              <div className="mt-3 grid gap-4 sm:grid-cols-2">
                {[
                  { title: a.reviewSteps, items: reviewSteps.map((s) => ({ href: stepHref(locale, course.id, s.key), label: s.title })) },
                  { title: a.reviewLessons, items: result.review.lessons.map((l) => ({ href: lessonHref(locale, l), label: lessonTitles[l] ?? l })) },
                ]
                  .filter((g) => g.items.length > 0)
                  .map((g) => (
                    <div key={g.title}>
                      <p className="text-xs font-medium uppercase tracking-wider text-ink-500">{g.title}</p>
                      <ul className="mt-1.5 space-y-1 text-sm">
                        {g.items.map((i) => (
                          <li key={i.href}>
                            <Link href={i.href} className="inline-flex items-start gap-1 text-accent-700 hover:underline">
                              <ChevronRight className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                              {i.label}
                            </Link>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
              </div>
            </details>
          )}
          <Link href={course.href} className={`${primaryBtn} mt-5`}>
            {a.studyAgain}
          </Link>
        </>
      )}
    </section>
  );
}

export function ExamClient({ course, locale, lessonTitles }: { course: CourseView; locale: Locale; lessonTitles: Record<string, string> }) {
  const a = ta(locale);
  const { session, ready } = useAcademySession();
  const token = session?.token ?? null;
  const apiCourse = useApiCourse(course.id);

  const [phase, setPhase] = useState<'loading' | 'signedout' | 'status' | 'open' | 'error'>('loading');
  const [status, setStatus] = useState<ExamStatus | null>(null);
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [result, setResult] = useState<ExamResult | null>(null);
  const [answers, setAnswers] = useState<Answers>({});
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [offline, setOffline] = useState(false);
  const [announce, setAnnounce] = useState('');
  const [erasing, setErasing] = useState(false);
  const [erased, setErased] = useState(false);
  const [reload, setReload] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  /** Server clock minus browser clock, so the countdown follows the server. */
  const [skew, setSkew] = useState(0);
  const lastSaved = useRef('');
  const submittingRef = useRef(false);
  const lastAuto = useRef(0);
  const attemptRef = useRef<Attempt | null>(null);
  attemptRef.current = attempt;
  const headRef = useRef<HTMLLegendElement>(null);

  const base = `/me/exams/${encodeURIComponent(course.id)}`;
  const attemptPath = attempt ? `/me/exams/attempts/${encodeURIComponent(attempt.id)}` : '';

  const refreshStatus = useCallback(async () => {
    const s = await api<ExamStatus>(base);
    setStatus(s);
    return s;
  }, [base]);

  const openAttempt = (att: Attempt) => {
    const server = att.answers ?? {};
    setAttempt(att);
    setAnswers(Object.keys(server).length ? server : loadDraft(att.id));
    lastSaved.current = JSON.stringify(server);
    setSkew(att.server_now ? Date.parse(att.server_now) - Date.now() : 0);
    setNow(Date.now());
    submittingRef.current = false;
    lastAuto.current = 0;
    setIndex(0);
    setConfirming(false);
    setOffline(false);
    setError(null);
    setPhase('open');
    window.scrollTo({ top: 0 });
  };

  useEffect(() => {
    if (!ready) return;
    if (!token) {
      if (attemptRef.current) setNotice(a.sessionLost);
      setAttempt(null);
      setResult(null);
      setStatus(null);
      setPhase('signedout');
      return;
    }
    let alive = true;
    (async () => {
      setPhase('loading');
      setErased(false);
      setNotice(null);
      const s = await refreshStatus();
      if (!alive) return;
      setResult(s.open_attempt ? null : s.last_result);
      setPhase('status');
    })().catch((e) => {
      if (!alive) return;
      if (isAcademyError(e) && e.status === 401) return; // session cleared; the effect re-runs signed out
      setError(errorMessage(e, a));
      setPhase('error');
    });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, token, refreshStatus, reload]);

  useEffect(() => {
    if (attempt) saveDraft(attempt.id, answers);
  }, [attempt, answers]);

  const finish = useCallback(
    async (att: Attempt, r: ExamResult, note: string | null) => {
      clearDraft(att.id);
      setResult(r);
      // The attempt is spent: do not offer the exam while the fresh status is on its way.
      setStatus((s) => s && { ...s, open_attempt: null, attempts_left: 0, last_result: r, certificate: r.certificate });
      setAttempt(null);
      setNotice(note);
      setConfirming(false);
      setPhase('status');
      window.scrollTo({ top: 0 });
      try {
        await refreshStatus();
      } catch {
        // the result is shown either way
      }
    },
    [refreshStatus],
  );

  /** The server closed this exam (time ran out, or another tab sent it): show its result. */
  const settle = useCallback(
    async (att: Attempt, e: AcademyError): Promise<boolean> => {
      try {
        const st = await api<AttemptState>(`/me/exams/attempts/${encodeURIComponent(att.id)}`);
        if (st.status === 'open') return false;
        // Out of time is said on the result itself.
        await finish(att, st.result, e.status === 409 ? a.alreadySubmitted : null);
        return true;
      } catch {
        return false;
      }
    },
    [finish, a],
  );

  // Save the answers on the server as the candidate goes, and keep retrying
  // while offline, so a closed tab still ends in a graded result.
  useEffect(() => {
    if (!attempt || phase !== 'open') return;
    const body = JSON.stringify(answers);
    if (body === lastSaved.current) return;
    let alive = true;
    let timer = 0;
    const save = () => {
      api(`${attemptPath}/answers`, { method: 'PUT', json: { answers } })
        .then(() => {
          lastSaved.current = body;
          if (alive) setOffline(false);
        })
        .catch((e) => {
          if (!alive) return;
          if (isAcademyError(e) && (e.status === 409 || e.status === 410)) {
            void settle(attempt, e);
            return;
          }
          if (isAcademyError(e) && e.status === 401) return; // the session effect takes over
          setOffline(true);
          timer = window.setTimeout(save, SAVE_RETRY_MS);
        });
    };
    timer = window.setTimeout(save, 700);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [attempt, attemptPath, answers, phase, settle, a]);

  const submit = useCallback(async () => {
    if (!attempt || submittingRef.current) return;
    submittingRef.current = true;
    setBusy(true);
    setError(null);
    try {
      const r = await api<ExamResult>(`${attemptPath}/submit`, { method: 'POST', json: { answers } });
      await finish(attempt, r, null);
    } catch (e) {
      if (isAcademyError(e) && (e.status === 409 || e.status === 410) && (await settle(attempt, e))) return;
      setError(errorMessage(e, a));
      submittingRef.current = false;
    } finally {
      setBusy(false);
    }
  }, [attempt, attemptPath, answers, finish, settle, a]);

  // Countdown on the server's clock; at zero it submits and retries every 5 s.
  useEffect(() => {
    if (phase !== 'open') return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [phase]);
  const remaining = attempt ? Date.parse(attempt.expires_at) - (now + skew) : 0;
  const minutesLeft = Math.ceil(remaining / 60_000);
  const warn = phase === 'open' && remaining > 0 ? (minutesLeft <= 1 ? 1 : minutesLeft <= 5 ? 5 : 0) : 0;
  useEffect(() => {
    setAnnounce(warn === 1 ? a.timeLowOne : warn === 5 ? fmt(a.timeLow, { n: 5 }) : '');
  }, [warn, a]);
  useEffect(() => {
    if (phase !== 'open' || !attempt || remaining > 0 || Date.now() - lastAuto.current < 5000) return;
    lastAuto.current = Date.now();
    void submit();
  }, [phase, attempt, remaining, submit]);

  useEffect(() => {
    if (phase === 'open') headRef.current?.focus({ preventScroll: true });
  }, [index, phase]);

  /** Start, or come back to the open exam (the server answers with the same one). */
  const start = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const att = await api<Attempt>(`${base}/attempts`, { method: 'POST', json: { locale } });
      setResult(null);
      openAttempt(att);
    } catch (e) {
      setError(errorMessage(e, a));
      try {
        const s = await refreshStatus();
        setResult(s.last_result);
      } catch {
        // keep the previous status
      }
    } finally {
      setBusy(false);
    }
  };

  const erase = async () => {
    setBusy(true);
    setError(null);
    try {
      await api('/me', { method: 'DELETE' });
      setErasing(false);
      setErased(true);
      clearSession();
    } catch (e) {
      setError(errorMessage(e, a));
    } finally {
      setBusy(false);
    }
  };

  const pick = (qid: string, oid: string, multiple: boolean, checked: boolean) => {
    setConfirming(false);
    setAnswers((prev) => {
      const cur = prev[qid] ?? [];
      const next = multiple ? (checked ? [...new Set([...cur, oid])] : cur.filter((x) => x !== oid)) : [oid];
      return { ...prev, [qid]: next };
    });
  };

  const shell = 'mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-12';
  const title = <h1 className="text-3xl font-semibold tracking-tight text-ink-900">{a.examTitle}</h1>;

  // ---- answering, one question at a time
  if (phase === 'open' && attempt) {
    const questions = attempt.questions;
    const total = questions.length;
    const isDone = (id: string) => (answers[id] ?? []).length > 0;
    const unanswered = questions.filter((q) => !isDone(q.id)).length;
    const i = Math.min(index, total - 1);
    const q = questions[i];
    const multiple = q.type === 'multiple';
    const chosen = answers[q.id] ?? [];
    const last = i === total - 1;
    const low = remaining < 5 * 60 * 1000;
    return (
      <div className={shell}>
        {title}
        <section className={`${card} mt-6 p-4 sm:p-6`} aria-label={a.examTitle}>
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="tabular-nums text-ink-600">{fmt(a.questionN, { n: i + 1, m: total })}</span>
            <span role="timer" className={`inline-flex items-center gap-1.5 font-semibold tabular-nums ${low ? 'text-red-700' : 'text-ink-900'}`}>
              <Timer className="h-4 w-4" aria-hidden />
              {fmt(a.timeLeft, { time: clock(remaining) })}
            </span>
          </div>
          <p className="sr-only" aria-live="polite">
            {announce}
          </p>
          <nav aria-label={a.questionsNav} className="mt-4 flex flex-wrap gap-1.5">
            {questions.map((x, n) => (
              <button
                key={x.id}
                type="button"
                aria-current={n === i ? 'step' : undefined}
                aria-label={fmt(a.dotLabel, { n: n + 1, state: isDone(x.id) ? a.answeredWord : a.blankWord })}
                onClick={() => setIndex(n)}
                className={`grid h-8 w-8 place-items-center rounded-lg border text-xs font-semibold tabular-nums ${
                  isDone(x.id) ? 'border-accent-200 bg-accent-50 text-accent-700' : 'border-line text-ink-500 hover:border-ink-300'
                } ${n === i ? 'ring-2 ring-accent-600 ring-offset-1' : ''}`}
              >
                {n + 1}
              </button>
            ))}
          </nav>

          <fieldset className="mt-6">
            <legend ref={headRef} tabIndex={-1} className="w-full focus:outline-none">
              <span className="block text-lg font-medium leading-7 text-ink-900">{q.prompt}</span>
              {multiple && <span className="mt-1 block text-sm text-ink-500">{a.selectAll}</span>}
            </legend>
            <div className="mt-4 space-y-2">
              {q.options.map((o) => {
                const on = chosen.includes(o.id);
                return (
                  <label
                    key={o.id}
                    className={`flex cursor-pointer items-start gap-3 rounded-[10px] border px-3.5 py-2.5 text-[15px] leading-6 transition-colors focus-within:ring-2 focus-within:ring-accent-200 ${
                      on ? 'border-accent-400 bg-accent-50/70 text-ink-900' : 'border-line text-ink-700 hover:border-ink-300'
                    }`}
                  >
                    <input
                      type={multiple ? 'checkbox' : 'radio'}
                      name={`exam-${attempt.id}-${q.id}`}
                      value={o.id}
                      checked={on}
                      disabled={busy}
                      onChange={(e) => pick(q.id, o.id, multiple, e.target.checked)}
                      className="mt-1.5 h-4 w-4 shrink-0 accent-accent-600"
                    />
                    <span>{o.text}</span>
                  </label>
                );
              })}
            </div>
          </fieldset>

          <div className="mt-6 flex flex-wrap items-center gap-2">
            <button type="button" className={ghostBtn} disabled={i === 0} onClick={() => setIndex(i - 1)}>
              <ArrowLeft className="h-4 w-4" aria-hidden />
              {a.previous}
            </button>
            {!last && (
              <button type="button" className={primaryBtn} onClick={() => setIndex(i + 1)}>
                {a.next}
                <ArrowRight className="h-4 w-4" aria-hidden />
              </button>
            )}
            {(last || unanswered === 0 || remaining <= 0) && !confirming && (
              <button
                type="button"
                className={last ? primaryBtn : ghostBtn}
                disabled={busy}
                onClick={() => (remaining > 0 ? setConfirming(true) : void submit())}
              >
                {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
                {busy ? a.submitting : a.submit}
              </button>
            )}
          </div>

          {confirming && (
            <div role="alertdialog" aria-labelledby="exam-confirm" className="mt-4 rounded-[12px] border border-amber-200 bg-amber-50 p-4">
              <p id="exam-confirm" className="flex items-start gap-2 text-sm text-amber-900">
                <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                {unanswered === 0 ? a.confirmReady : unanswered === 1 ? a.confirmUnansweredOne : fmt(a.confirmUnanswered, { n: unanswered })}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" onClick={() => void submit()} disabled={busy} className={primaryBtn}>
                  {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
                  {busy ? a.submitting : unanswered === 0 ? a.confirmYes : a.confirmSubmit}
                </button>
                <button
                  type="button"
                  className={ghostBtn}
                  disabled={busy}
                  onClick={() => {
                    setConfirming(false);
                    const blank = questions.findIndex((x) => !isDone(x.id));
                    if (blank >= 0) setIndex(blank);
                  }}
                >
                  {a.keepAnswering}
                </button>
              </div>
            </div>
          )}
          {remaining <= 0 && <p className="mt-4 text-sm text-ink-600">{a.timeUp}</p>}
          {offline && (
            <p role="status" className="mt-4 text-sm text-amber-800">
              {a.offlineNote}
            </p>
          )}
          {error && (
            <p role="alert" className={`${errorBox} mt-4`}>
              {error}
            </p>
          )}
        </section>
      </div>
    );
  }

  // ---- signed out, loading, error, rules / wait / certificate / result
  const facts = examFacts(status?.rules ?? apiCourse?.exam);
  const cert = status?.certificate ?? null;
  const waiting = !!status && !cert && !status.open_attempt && status.attempts_left === 0;
  const canStart = !!status && !cert && !waiting;
  return (
    <div className={shell}>
      {title}
      <div className="mt-6 space-y-5">
        {erased && (
          <p role="status" className="text-sm font-medium text-emerald-700">
            {a.eraseDone}
          </p>
        )}
        {notice && (
          <p role="status" className="rounded-[9px] border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
            {notice}
          </p>
        )}

        {phase === 'signedout' && (
          <>
            <p className="max-w-[68ch] text-[17px] leading-7 text-ink-600">{a.examSignedOut}</p>
            <div className="grid items-start gap-5 md:grid-cols-2">
              <section className={`${card} p-5`} aria-label={a.dialogSignup}>
                <EmailCodeForm locale={locale} intro={a.returnHint} />
              </section>
              <section className="rounded-[14px] bg-canvas p-5" aria-labelledby="exam-facts">
                <h2 id="exam-facts" className="text-sm font-semibold text-ink-900">
                  {a.certTitleHome}
                </h2>
                <ul className="mt-2 list-disc space-y-1.5 pl-5 text-sm leading-6 text-ink-700">
                  {a.certPoints.map((p) => (
                    <li key={p}>{fmt(p, facts)}</li>
                  ))}
                </ul>
              </section>
            </div>
          </>
        )}

        {phase === 'loading' && (
          <p className="flex items-center gap-2 text-sm text-ink-500">
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />
            {a.loading}
          </p>
        )}

        {phase === 'error' && (
          <div className={`${card} p-5`}>
            <p role="alert" className="text-sm text-red-700">
              {error ?? a.errorGeneric}
            </p>
            <button
              type="button"
              className={`${ghostBtn} mt-3`}
              onClick={() => {
                setError(null);
                setReload((n) => n + 1);
              }}
            >
              {a.tryAgain}
            </button>
          </div>
        )}

        {phase === 'status' && status && session && (
          <>
            {result && (result.passed || !canStart) && (
              <ResultView result={result} status={status} course={course} locale={locale} lessonTitles={lessonTitles} email={session.learner.email} />
            )}

            <section className={`${card} p-5 sm:p-6`}>
              <p className="break-words text-sm text-ink-600">
                <span className="font-semibold text-ink-900">{session.learner.name}</span> &middot; {session.learner.email} &middot;{' '}
                <button type="button" onClick={() => void signOut()} className="font-medium text-accent-700 hover:underline">
                  {a.signOut}
                </button>
              </p>

              {cert && !result?.passed && (
                <>
                  <h2 className="mt-4 text-xl font-semibold text-ink-900">{a.alreadyCertified}</h2>
                  <CertificateBox cert={cert} locale={locale} />
                </>
              )}

              {waiting && !result && (
                <>
                  <h2 className="mt-4 text-xl font-semibold text-ink-900">{a.waitTitle}</h2>
                  {status.next_attempt_at && (
                    <p className="mt-1 text-sm text-ink-700">{fmt(a.nextAttemptAt, { time: formatDate(status.next_attempt_at, locale, true) })}</p>
                  )}
                </>
              )}

              {canStart && (
                <>
                  <h2 className="mt-4 text-xl font-semibold text-ink-900">{a.rulesTitle}</h2>
                  <ul className="mt-3 list-disc space-y-1.5 pl-5 text-[15px] leading-6 text-ink-700">
                    {a.rules.map((r) => (
                      <li key={r}>{fmt(r, facts)}</li>
                    ))}
                  </ul>
                  <p className="mt-3 text-sm text-ink-500">{a.nameOnCertificate}</p>
                  {status.open_attempt ? (
                    <p className="mt-3 text-sm font-medium text-ink-900">
                      {fmt(a.openAttemptUntil, { time: formatDate(status.open_attempt.expires_at, locale, true) })}
                    </p>
                  ) : (
                    status.last_result && (
                      <p className="mt-3 text-sm text-ink-600">{fmt(a.lastScore, { c: status.last_result.correct, t: status.last_result.total })}</p>
                    )
                  )}
                  <button type="button" onClick={start} disabled={busy} className={`${primaryBtn} mt-5`}>
                    {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
                    {busy ? a.starting : status.open_attempt ? a.resumeExam : a.startExam}
                    {!busy && <ArrowRight className="h-4 w-4" aria-hidden />}
                  </button>
                </>
              )}

              {error && (
                <p role="alert" className={`${errorBox} mt-4`}>
                  {error}
                </p>
              )}

              <div className="mt-8 border-t border-line pt-4">
                {erasing ? (
                  <>
                    <p className="text-sm text-ink-700">{a.eraseConfirm}</p>
                    <div className="mt-3 flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={erase}
                        className="rounded-[9px] bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-60"
                      >
                        {a.eraseYes}
                      </button>
                      <button type="button" className={ghostBtn} disabled={busy} onClick={() => setErasing(false)}>
                        {a.eraseNo}
                      </button>
                    </div>
                  </>
                ) : (
                  <button type="button" onClick={() => setErasing(true)} className="text-sm text-ink-500 hover:text-red-700 hover:underline">
                    {a.erase}
                  </button>
                )}
              </div>
            </section>
          </>
        )}

        <Link href={catalogHref(locale)} className="inline-flex items-center gap-1 text-sm text-accent-700 hover:underline">
          {a.allCourses}
        </Link>
      </div>
    </div>
  );
}
