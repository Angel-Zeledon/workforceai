'use client';

/**
 * Course exam (signed-in learners): status and rules, start or resume an
 * attempt, answer with a countdown (auto-submit at zero), then the result:
 * score, per-module and per-kind bars and what to review. The API never says
 * which question was wrong, and neither does this page.
 */
import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowRight, Award, BadgeCheck, ChevronRight, CircleAlert, LoaderCircle, Timer, TriangleAlert } from 'lucide-react';

import { CertificateActions } from '@/components/academy/CertificateActions';
import { ExamStatusLine, RulesList, SignInPrompt } from '@/components/academy/CourseWidgets';
import {
  api,
  isAcademyError,
  percent,
  useAcademySession,
  useApiCourse,
  type Attempt,
  type AttemptState,
  type ExamResult,
  type ExamStatus,
} from '@/lib/academy';
import { ta, type AcademyDict } from '@/lib/academy-i18n';
import { catalogHref, certificatesHref, lessonHref, stepHref, type CourseView } from '@/lib/course-links';
import { fmt, type Locale } from '@/lib/i18n';

const card = 'rounded-[14px] border border-line bg-surface';
const DRAFT_PREFIX = 'mlflow-learn:academy-exam:';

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
  if (e.code === 'attempts_exhausted') return a.attemptsExhausted;
  if (e.code === 'attempt_expired') return a.attemptExpired;
  if (e.code === 'already_submitted') return a.alreadySubmitted;
  if (e.status === 429) return fmt(a.errorRateLimit, { n: e.retryAfter ?? 60 });
  return a.errorGeneric;
}

function clock(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, '0')}`;
}

function ScoreBar({ label, correct, total }: { label: string; correct: number; total: number }) {
  const pct = total ? Math.round((correct / total) * 100) : 0;
  return (
    <li>
      <div className="flex items-baseline justify-between gap-3 text-sm">
        <span className="min-w-0 truncate text-ink-700">{label}</span>
        <span className="shrink-0 tabular-nums text-ink-500">
          {correct}/{total}
        </span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-ink-100" aria-hidden>
        <div className="h-full rounded-full bg-accent-600" style={{ width: `${pct}%` }} />
      </div>
    </li>
  );
}

function ResultView({
  result,
  status,
  course,
  locale,
  lessonTitles,
  heading,
}: {
  result: ExamResult;
  status: ExamStatus | null;
  course: CourseView;
  locale: Locale;
  lessonTitles: Record<string, string>;
  heading: string;
}) {
  const a = ta(locale);
  const steps = course.modules.flatMap((m) => m.steps);
  const reviewSteps = result.review.steps.map((k) => steps.find((s) => s.key === k)).filter((s) => s !== undefined);
  const reviewLessons = result.review.lessons;
  const cert = result.certificate ?? status?.certificate ?? null;
  return (
    <section className={`${card} p-5`} aria-labelledby="exam-result">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="exam-result" className="text-xs font-semibold uppercase tracking-wider text-ink-500">
            {heading}
          </h2>
          <p className="mt-1 text-4xl font-semibold tabular-nums tracking-tight text-ink-900">{percent(result.score)} %</p>
          <p className="mt-1 text-sm text-ink-600">
            {fmt(a.scoreLine, { c: result.correct, t: result.total, p: percent(result.pass_score) })}
          </p>
        </div>
        {result.passed ? (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-sm font-medium text-emerald-700">
            <BadgeCheck className="h-4 w-4" aria-hidden />
            {a.passed}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-sm font-medium text-amber-800">
            <CircleAlert className="h-4 w-4" aria-hidden />
            {a.failed}
          </span>
        )}
      </div>

      <div className="mt-5 grid gap-5 sm:grid-cols-2">
        {result.by_module.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-ink-900">{a.byModule}</h3>
            <ul className="mt-2 space-y-2.5">
              {result.by_module.map((m) => (
                <ScoreBar
                  key={m.module}
                  label={course.modules.find((x) => x.id === m.module)?.title ?? m.module}
                  correct={m.correct}
                  total={m.total}
                />
              ))}
            </ul>
          </div>
        )}
        {result.by_kind.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-ink-900">{a.byKind}</h3>
            <ul className="mt-2 space-y-2.5">
              {result.by_kind.map((k) => (
                <ScoreBar key={k.kind} label={k.kind === 'app' ? a.kindAppLong : a.kindConceptLong} correct={k.correct} total={k.total} />
              ))}
            </ul>
          </div>
        )}
      </div>

      {!result.passed && (reviewSteps.length > 0 || reviewLessons.length > 0) && (
        <div className="mt-6 border-t border-line pt-5">
          <h3 className="text-sm font-semibold text-ink-900">{a.reviewTitle}</h3>
          <div className="mt-2 grid gap-4 sm:grid-cols-2">
            {reviewSteps.length > 0 && (
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-ink-500">{a.reviewSteps}</p>
                <ul className="mt-1.5 space-y-1 text-sm">
                  {reviewSteps.map((s) => (
                    <li key={s.key}>
                      <Link href={stepHref(locale, course.id, s.key)} className="inline-flex items-start gap-1 text-accent-700 hover:underline">
                        <ChevronRight className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                        {s.title}
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {reviewLessons.length > 0 && (
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-ink-500">{a.reviewLessons}</p>
                <ul className="mt-1.5 space-y-1 text-sm">
                  {reviewLessons.map((slug) => (
                    <li key={slug}>
                      <Link href={lessonHref(locale, slug)} className="inline-flex items-start gap-1 text-accent-700 hover:underline">
                        <ChevronRight className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                        {lessonTitles[slug] ?? slug}
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      )}

      {!result.passed && status && !status.certificate && (
        <div className="mt-5 border-t border-line pt-4">
          <ExamStatusLine status={status} locale={locale} />
        </div>
      )}

      {result.passed && cert && (
        <div className="mt-6 rounded-[12px] border border-emerald-200 bg-emerald-50/40 p-4">
          <p className="flex items-center gap-2 text-sm font-semibold text-ink-900">
            <Award className="h-4 w-4 text-emerald-600" aria-hidden />
            {a.certificateEarned}
          </p>
          <p className="mt-1 text-xs text-ink-500">
            {a.certificateCode}: <span className="font-mono text-ink-800">{cert.code}</span>
          </p>
          <div className="mt-3">
            <CertificateActions code={cert.code} locale={locale} />
          </div>
          <Link href={certificatesHref(locale)} className="mt-3 inline-flex items-center gap-1 text-sm text-accent-700 hover:underline">
            {a.viewCertificates}
            <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        </div>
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
  const [result, setResult] = useState<{ value: ExamResult; fresh: boolean } | null>(null);
  const [answers, setAnswers] = useState<Answers>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  /** Server clock minus browser clock, so the countdown follows the server. */
  const [skew, setSkew] = useState(0);
  const lastSaved = useRef('');
  const submittingRef = useRef(false);
  const autoRef = useRef(false);

  const base = `/me/exams/${encodeURIComponent(course.id)}`;

  const refreshStatus = useCallback(async () => {
    const s = await api<ExamStatus>(base);
    setStatus(s);
    return s;
  }, [base]);

  const openAttempt = (att: Attempt) => {
    setAttempt(att);
    const server = att.answers ?? {};
    setAnswers(Object.keys(server).length ? server : loadDraft(att.id));
    lastSaved.current = JSON.stringify(server);
    setSkew(att.server_now ? Date.parse(att.server_now) - Date.now() : 0);
    autoRef.current = false;
    submittingRef.current = false;
    setConfirming(false);
    setPhase('open');
  };

  useEffect(() => {
    if (!ready) return;
    if (!token) {
      setPhase('signedout');
      return;
    }
    let alive = true;
    (async () => {
      setPhase('loading');
      const s = await refreshStatus();
      if (!alive) return;
      if (s.open_attempt) {
        const st = await api<AttemptState>(`/me/exams/attempts/${encodeURIComponent(s.open_attempt.id)}`);
        if (!alive) return;
        if (st.status === 'open') {
          openAttempt(st.attempt);
          return;
        }
        setResult({ value: st.result, fresh: false });
        await refreshStatus();
      } else if (s.last_result) {
        setResult({ value: s.last_result, fresh: false });
      }
      if (alive) setPhase('status');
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
  }, [ready, token, refreshStatus]);

  useEffect(() => {
    if (attempt) saveDraft(attempt.id, answers);
  }, [attempt, answers]);

  // Save the answers on the server as the candidate goes, so a closed tab or a
  // dropped connection still ends in a graded result.
  useEffect(() => {
    if (!attempt || phase !== 'open') return;
    const body = JSON.stringify(answers);
    if (body === lastSaved.current) return;
    const t = window.setTimeout(() => {
      api(`/me/exams/attempts/${encodeURIComponent(attempt.id)}/answers`, { method: 'PUT', json: { answers } })
        .then(() => {
          lastSaved.current = body;
        })
        .catch(() => undefined); // retried on the next change; submit sends everything anyway
    }, 700);
    return () => window.clearTimeout(t);
  }, [attempt, answers, phase]);

  const finish = useCallback(
    async (att: Attempt, r: ExamResult, note: string | null) => {
      clearDraft(att.id);
      setResult({ value: r, fresh: true });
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

  const submit = useCallback(async () => {
    if (!attempt || submittingRef.current) return;
    submittingRef.current = true;
    setBusy(true);
    setError(null);
    try {
      const r = await api<ExamResult>(`/me/exams/attempts/${encodeURIComponent(attempt.id)}/submit`, { method: 'POST', json: { answers } });
      await finish(attempt, r, null);
    } catch (e) {
      if (isAcademyError(e) && (e.status === 409 || e.status === 410)) {
        try {
          const st = await api<AttemptState>(`/me/exams/attempts/${encodeURIComponent(attempt.id)}`);
          if (st.status !== 'open') {
            await finish(attempt, st.result, errorMessage(e, a));
            return;
          }
        } catch {
          // fall through to the inline error
        }
      }
      setError(errorMessage(e, a));
      submittingRef.current = false;
    } finally {
      setBusy(false);
    }
  }, [attempt, answers, finish, a]);

  // countdown + auto-submit
  useEffect(() => {
    if (phase !== 'open') return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [phase]);
  const remaining = attempt ? Date.parse(attempt.expires_at) - (now + skew) : 0;
  useEffect(() => {
    // submit() ignores calls while one is in flight, so a failed auto-submit retries each second
    if (phase === 'open' && attempt && remaining <= 0) {
      autoRef.current = true;
      void submit();
    }
  }, [phase, attempt, remaining, submit]);

  const start = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const att = await api<Attempt>(`${base}/attempts`, { method: 'POST', json: { locale } });
      setResult(null);
      openAttempt(att);
      window.scrollTo({ top: 0 });
    } catch (e) {
      setError(errorMessage(e, a));
      try {
        await refreshStatus();
      } catch {
        // keep the previous status
      }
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

  const header = (
    <>
      <nav aria-label="Breadcrumb" className="mb-4 flex flex-wrap items-center gap-1 text-xs text-ink-500">
        <Link href={catalogHref(locale)} className="hover:text-ink-900">
          {a.courses}
        </Link>
        <ChevronRight className="h-3 w-3" aria-hidden />
        <Link href={course.href} className="hover:text-ink-900">
          {course.title}
        </Link>
      </nav>
      <h1 className="text-3xl font-semibold tracking-tight text-ink-900">{a.examTitle}</h1>
      <p className="mt-2 text-[17px] leading-7 text-ink-600">{course.title}</p>
    </>
  );

  // ---- answering
  if (phase === 'open' && attempt) {
    const total = attempt.questions.length;
    const answered = attempt.questions.filter((q) => (answers[q.id] ?? []).length > 0).length;
    const unanswered = total - answered;
    const low = remaining < 5 * 60 * 1000;
    return (
      <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        {header}
        <div className="sticky top-16 z-30 -mx-4 mt-6 border-b border-line bg-surface/95 px-4 py-2.5 backdrop-blur sm:mx-0 sm:rounded-[12px] sm:border">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm tabular-nums text-ink-700" aria-live="polite">
              {fmt(a.answered, { n: answered, m: total })}
            </span>
            <span
              className={`inline-flex items-center gap-1.5 text-sm font-medium tabular-nums ${low ? 'text-red-700' : 'text-ink-800'}`}
              aria-label={`${a.timeLeft} ${clock(remaining)}`}
            >
              <Timer className="h-4 w-4" aria-hidden />
              {clock(remaining)}
            </span>
          </div>
          {remaining <= 0 && <p className="mt-1 text-sm text-ink-600">{a.timeUp}</p>}
        </div>

        <ol className="mt-6 space-y-4">
          {attempt.questions.map((q, i) => {
            const multiple = q.type === 'multiple';
            const chosen = answers[q.id] ?? [];
            return (
              <li key={q.id} className={`${card} p-4 sm:p-5`}>
                <fieldset>
                  <legend className="w-full">
                    <span className="text-xs font-medium text-accent-700">{fmt(a.questionN, { n: i + 1 })}</span>
                    <span className="mt-1 block text-[15px] font-medium leading-6 text-ink-900">{q.prompt}</span>
                    <span className="mt-1 block text-xs text-ink-500">{multiple ? a.selectAll : a.selectOne}</span>
                  </legend>
                  <div className="mt-3 space-y-1.5">
                    {q.options.map((o) => {
                      const on = chosen.includes(o.id);
                      return (
                        <label
                          key={o.id}
                          className={`flex cursor-pointer items-start gap-2.5 rounded-[9px] border px-3 py-2 text-sm leading-6 transition-colors ${
                            on ? 'border-accent-300 bg-accent-50/60 text-ink-900' : 'border-line text-ink-700 hover:border-ink-300'
                          }`}
                        >
                          <input
                            type={multiple ? 'checkbox' : 'radio'}
                            name={`exam-${attempt.id}-${q.id}`}
                            value={o.id}
                            checked={on}
                            disabled={busy}
                            onChange={(e) => pick(q.id, o.id, multiple, e.target.checked)}
                            className="mt-1.5 h-3.5 w-3.5 shrink-0 accent-accent-600"
                          />
                          <span>{o.text}</span>
                        </label>
                      );
                    })}
                  </div>
                </fieldset>
              </li>
            );
          })}
        </ol>

        <div className="mt-6 space-y-3">
          {error && (
            <p role="alert" className="rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              {error}
            </p>
          )}
          {confirming && unanswered > 0 && (
            <div role="alertdialog" aria-labelledby="exam-confirm" className="rounded-[12px] border border-amber-200 bg-amber-50 p-4">
              <p id="exam-confirm" className="flex items-start gap-2 text-sm text-amber-900">
                <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                {fmt(a.confirmUnanswered, { n: unanswered })}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => void submit()}
                  disabled={busy}
                  className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-700 disabled:opacity-60"
                >
                  {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
                  {a.confirmSubmit}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirming(false)}
                  className="rounded-[9px] border border-line bg-surface px-3 py-1.5 text-sm text-ink-800 hover:border-ink-300"
                >
                  {a.keepAnswering}
                </button>
              </div>
            </div>
          )}
          {!confirming && (
            <button
              type="button"
              disabled={busy}
              onClick={() => (unanswered > 0 ? setConfirming(true) : void submit())}
              className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {busy && <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />}
              {busy ? a.submitting : a.submit}
            </button>
          )}
        </div>
      </div>
    );
  }

  // ---- signed out, loading, error, status + result
  const rules = status?.rules ?? apiCourse?.exam ?? null;
  const canStart = status && !status.certificate && !status.open_attempt && status.attempts_left > 0;
  return (
    <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
      {header}
      <div className="mt-6 space-y-4">
        {phase === 'signedout' && (
          <>
            <SignInPrompt locale={locale} title={a.examSignedOut} body={a.examSignedOutBody} />
            {rules && (
              <section className={`${card} p-4`}>
                <RulesList rules={rules} a={a} />
              </section>
            )}
          </>
        )}

        {phase === 'loading' && (
          <p className="flex items-center gap-2 text-sm text-ink-500">
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />
            {a.loading}
          </p>
        )}

        {phase === 'error' && (
          <div className={`${card} p-4`}>
            <p role="alert" className="text-sm text-red-700">
              {error ?? a.errorGeneric}
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-3 rounded-[9px] border border-line px-3 py-1.5 text-sm text-ink-800 hover:border-ink-300"
            >
              {a.tryAgain}
            </button>
          </div>
        )}

        {phase === 'status' && status && (
          <section className={`${card} p-5`}>
            <p className="text-sm leading-6 text-ink-600">{a.examBlurb}</p>
            <div className="mt-3">
              <RulesList rules={status.rules} a={a} />
            </div>
            <div className="mt-4 border-t border-line pt-4">
              <ExamStatusLine status={status} locale={locale} />
            </div>
            {notice && <p className="mt-3 text-sm text-amber-800">{notice}</p>}
            {error && (
              <p role="alert" className="mt-3 rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                {error}
              </p>
            )}
            {canStart && (
              <>
                <p className="mt-4 text-xs leading-5 text-ink-500">{a.examStartNote}</p>
                <button
                  type="button"
                  onClick={start}
                  disabled={busy}
                  className="mt-3 inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {busy ? <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden /> : <Timer className="h-4 w-4" aria-hidden />}
                  {busy ? a.starting : a.startExam}
                </button>
              </>
            )}
          </section>
        )}

        {phase === 'status' && result && (
          <ResultView
            result={result.value}
            status={status}
            course={course}
            locale={locale}
            lessonTitles={lessonTitles}
            heading={result.fresh ? a.resultTitle : a.lastResult}
          />
        )}

        {phase === 'status' && status?.certificate && !result?.value.passed && (
          <section className={`${card} border-emerald-200 bg-emerald-50/40 p-4`}>
            <p className="flex items-center gap-2 text-sm font-semibold text-ink-900">
              <Award className="h-4 w-4 text-emerald-600" aria-hidden />
              {a.alreadyCertified}
            </p>
            <p className="mt-1 text-xs text-ink-500">
              {a.certificateCode}: <span className="font-mono text-ink-800">{status.certificate.code}</span>
            </p>
            <div className="mt-3">
              <CertificateActions code={status.certificate.code} locale={locale} />
            </div>
          </section>
        )}

        <Link href={course.href} className="inline-flex items-center gap-1 text-sm text-accent-700 hover:underline">
          {a.backToCourse}
        </Link>
      </div>
    </div>
  );
}
