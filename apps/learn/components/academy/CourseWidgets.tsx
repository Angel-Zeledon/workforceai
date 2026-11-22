'use client';

/**
 * Client widgets of the course pages: progress (server when signed in, this
 * browser otherwise), module and step lists, the course sidebar, the done
 * toggle, and the exam / certificate / sign-in cards.
 */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import {
  ArrowRight,
  Award,
  BadgeCheck,
  Check,
  Circle,
  CircleCheck,
  Clock,
  GraduationCap,
  Lightbulb,
  LoaderCircle,
  Menu,
  MousePointerClick,
  ShieldCheck,
  UserRound,
  X,
} from 'lucide-react';

import {
  api,
  formatDate,
  openSignIn,
  percent,
  useAcademySession,
  useApiCourse,
  useCourseProgress,
  type ExamRules,
  type ExamStatus,
} from '@/lib/academy';
import { ta, type AcademyDict } from '@/lib/academy-i18n';
import { catalogHref, certificatesHref, examHref, verifyHref, type CourseView, type StepKind } from '@/lib/course-links';
import { fmt, type Locale } from '@/lib/i18n';

const card = 'rounded-[14px] border border-line bg-surface';

export function KindBadge({ kind, locale }: { kind: StepKind; locale: Locale }) {
  const a = ta(locale);
  return kind === 'app' ? (
    <span className="inline-flex items-center gap-1 rounded-md border border-accent-200 bg-accent-50 px-1.5 py-px text-[11px] font-medium text-accent-700">
      <MousePointerClick className="h-3 w-3" aria-hidden />
      {a.kindApp}
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-1.5 py-px text-[11px] font-medium text-amber-800">
      <Lightbulb className="h-3 w-3" aria-hidden />
      {a.kindConcept}
    </span>
  );
}

function Bar({ n, m, label }: { n: number; m: number; label: string }) {
  const pct = m ? Math.round((n / m) * 100) : 0;
  return (
    <div>
      <div
        className="h-1.5 overflow-hidden rounded-full bg-ink-100"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={m}
        aria-valuenow={n}
        aria-label={label}
      >
        <div className="h-full rounded-full bg-accent-600 transition-all" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-1.5 text-xs text-ink-500">{label}</p>
    </div>
  );
}

function allKeys(course: CourseView): string[] {
  return course.modules.flatMap((m) => m.steps.map((s) => s.key));
}

/** Progress bar on a catalog card: shown once there is any progress or the learner is signed in. */
export function CatalogProgress({ course, locale }: { course: CourseView; locale: Locale }) {
  const a = ta(locale);
  const { done, ready, signedIn } = useCourseProgress(course.id);
  const keys = allKeys(course);
  const n = keys.filter((k) => done.has(k)).length;
  if (!ready || (!signedIn && n === 0)) return null;
  return (
    <div className="mt-4">
      <Bar n={n} m={keys.length} label={fmt(a.progressDone, { n, m: keys.length })} />
    </div>
  );
}

/** Start / Continue / Review link: first step not done yet. */
export function CourseCta({ course, locale, className }: { course: CourseView; locale: Locale; className?: string }) {
  const a = ta(locale);
  const { done } = useCourseProgress(course.id);
  const flat = course.modules.flatMap((m) => m.steps);
  const n = flat.filter((s) => done.has(s.key)).length;
  const next = flat.find((s) => !done.has(s.key));
  const target = next ?? flat[0];
  if (!target) return null;
  const label = n === 0 ? a.startCourse : next ? a.continueCourse : a.reviewCourse;
  return (
    <Link
      href={target.href}
      className={
        className ??
        'inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700'
      }
    >
      {label}
      <ArrowRight className="h-4 w-4" aria-hidden />
    </Link>
  );
}

/** Progress summary card on the course page. */
export function CourseProgressCard({ course, locale }: { course: CourseView; locale: Locale }) {
  const a = ta(locale);
  const { done, ready, signedIn } = useCourseProgress(course.id);
  const keys = allKeys(course);
  const n = keys.filter((k) => done.has(k)).length;
  return (
    <section className={`${card} p-4`} aria-labelledby="course-progress">
      <h2 id="course-progress" className="text-sm font-semibold text-ink-900">
        {a.yourProgress}
      </h2>
      <div className="mt-3">
        <Bar n={ready ? n : 0} m={keys.length} label={fmt(a.progressDone, { n: ready ? n : 0, m: keys.length })} />
      </div>
      {ready && <p className="mt-2 text-xs text-ink-500">{signedIn ? a.progressSynced : a.progressLocal}</p>}
    </section>
  );
}

/** Modules with their step rows (course page). */
export function ModuleList({ course, locale }: { course: CourseView; locale: Locale }) {
  const a = ta(locale);
  const { done } = useCourseProgress(course.id);
  return (
    <ol className="space-y-4">
      {course.modules.map((m) => {
        const n = m.steps.filter((s) => done.has(s.key)).length;
        return (
          <li key={m.id} className={`${card} p-4 sm:p-5`}>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <p className="text-xs font-medium text-accent-700">{fmt(a.moduleN, { n: m.index })}</p>
              <p className="text-xs tabular-nums text-ink-500">{fmt(a.progressDone, { n, m: m.steps.length })}</p>
            </div>
            <h3 className="mt-1 text-base font-semibold text-ink-900">{m.title}</h3>
            <p className="mt-1 text-sm leading-6 text-ink-600">{m.description}</p>
            <ol className="mt-3 divide-y divide-line border-t border-line">
              {m.steps.map((s, i) => {
                const isDone = done.has(s.key);
                return (
                  <li key={s.key}>
                    <Link href={s.href} className="group flex items-center gap-3 py-2 text-sm">
                      <span className="flex h-5 w-5 shrink-0 items-center justify-center">
                        {isDone ? (
                          <CircleCheck className="h-4 w-4 text-emerald-600" aria-label={a.done} />
                        ) : (
                          <span className="text-xs tabular-nums text-ink-400">{i + 1}</span>
                        )}
                      </span>
                      <span className="min-w-0 flex-1 text-ink-800 group-hover:text-accent-700">{s.title}</span>
                      <span className="hidden sm:inline-flex">
                        <KindBadge kind={s.kind} locale={locale} />
                      </span>
                      {s.minutes > 0 && (
                        <span className="inline-flex shrink-0 items-center gap-1 text-xs tabular-nums text-ink-500">
                          <Clock className="h-3 w-3" aria-hidden />
                          {fmt(a.minutes, { n: s.minutes })}
                        </span>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ol>
          </li>
        );
      })}
    </ol>
  );
}

/** "Mark step as done" toggle. */
export function StepDoneButton({ courseId, stepKey, locale }: { courseId: string; stepKey: string; locale: Locale }) {
  const a = ta(locale);
  const { done, ready, signedIn, toggle } = useCourseProgress(courseId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const isDone = done.has(stepKey);
  return (
    <div className="flex flex-wrap items-center gap-3">
      <button
        type="button"
        disabled={!ready || busy}
        aria-pressed={isDone}
        onClick={async () => {
          setBusy(true);
          setError(false);
          try {
            await toggle(stepKey, !isDone);
          } catch {
            setError(true);
          } finally {
            setBusy(false);
          }
        }}
        className={
          isDone
            ? 'inline-flex items-center gap-1.5 rounded-[9px] border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-sm font-medium text-emerald-700 disabled:opacity-60'
            : 'inline-flex items-center gap-1.5 rounded-[9px] border border-line px-3 py-1.5 text-sm text-ink-700 hover:border-ink-300 disabled:opacity-60'
        }
      >
        {busy ? (
          <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />
        ) : isDone ? (
          <CircleCheck className="h-4 w-4" aria-hidden />
        ) : (
          <Circle className="h-4 w-4" aria-hidden />
        )}
        {busy ? a.saving : isDone ? a.stepDone : a.markStepDone}
      </button>
      {error ? (
        <span role="alert" className="text-xs text-red-700">
          {a.saveFailed}
        </span>
      ) : (
        ready &&
        !signedIn && (
          <button type="button" onClick={() => openSignIn('signup')} className="text-xs text-ink-500 hover:text-accent-700">
            {a.progressLocal}
          </button>
        )
      )}
    </div>
  );
}

/** Course outline: every module with its steps. Drawer under 1024px. */
export function CourseSidebar({ course, currentKey, locale }: { course: CourseView; currentKey?: string; locale: Locale }) {
  const a = ta(locale);
  const { done } = useCourseProgress(course.id);
  const [open, setOpen] = useState(false);
  const pathname = usePathname();
  useEffect(() => setOpen(false), [pathname]);

  const body = (
    <nav aria-label={a.outline} className="space-y-5">
      <div className="space-y-1 px-2">
        <Link href={catalogHref(locale)} className="block text-[11px] font-semibold uppercase tracking-wider text-ink-400 hover:text-ink-900">
          {a.allCourses}
        </Link>
        <Link href={course.href} className="block text-sm font-semibold text-ink-900 hover:text-accent-700">
          {course.title}
        </Link>
      </div>
      {course.modules.map((m) => (
        <div key={m.id}>
          <p className="px-2 text-[11px] font-semibold uppercase tracking-wider text-ink-400">{fmt(a.moduleN, { n: m.index })}</p>
          <p className="mt-0.5 px-2 text-[13px] font-medium text-ink-800">{m.title}</p>
          <ol className="mt-1 space-y-px">
            {m.steps.map((s, i) => {
              const active = s.key === currentKey;
              const isDone = done.has(s.key);
              return (
                <li key={s.key}>
                  <Link
                    href={s.href}
                    aria-current={active ? 'page' : undefined}
                    className={`flex items-start gap-2 rounded-lg px-2 py-1.5 text-[13px] leading-5 transition-colors ${
                      active ? 'bg-accent-50 font-medium text-accent-700' : 'text-ink-600 hover:bg-ink-100 hover:text-ink-900'
                    }`}
                  >
                    <span className="mt-px flex h-4 w-4 shrink-0 items-center justify-center">
                      {isDone ? (
                        <Check className="h-3.5 w-3.5 text-emerald-600" aria-label={a.done} />
                      ) : (
                        <span className="text-[11px] tabular-nums text-ink-400">{i + 1}</span>
                      )}
                    </span>
                    <span>{s.title}</span>
                  </Link>
                </li>
              );
            })}
          </ol>
        </div>
      ))}
      <Link
        href={examHref(locale, course.id)}
        className="flex items-center gap-2 rounded-lg border-t border-line px-2 pt-4 text-[13px] font-medium text-ink-800 hover:text-accent-700"
      >
        <GraduationCap className="h-4 w-4 text-ink-400" aria-hidden />
        {a.examTitle}
      </Link>
    </nav>
  );

  return (
    <>
      <div className="sticky top-16 z-30 -mx-4 flex items-center border-b border-line bg-surface/90 px-4 py-2 backdrop-blur lg:hidden">
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-expanded={open}
          className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-sm text-ink-700"
        >
          <Menu className="h-4 w-4" aria-hidden />
          {a.outline}
        </button>
      </div>
      {open && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label={a.outline}>
          <button type="button" className="absolute inset-0 bg-ink-950/30" aria-label={a.close} onClick={() => setOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-[85%] max-w-xs overflow-y-auto bg-surface p-4 shadow-xl">
            <div className="mb-3 flex justify-end">
              <button type="button" onClick={() => setOpen(false)} className="rounded-md p-1 text-ink-500 hover:bg-ink-100" aria-label={a.close}>
                <X className="h-4 w-4" aria-hidden />
              </button>
            </div>
            {body}
          </div>
        </div>
      )}
      <aside className="sticky top-16 hidden h-[calc(100vh-4rem)] w-64 shrink-0 overflow-y-auto border-r border-line py-6 pr-4 lg:block">
        {body}
      </aside>
    </>
  );
}

/** Signed-out call to action with the sign-in dialog. */
export function SignInPrompt({ locale, title, body }: { locale: Locale; title?: string; body?: string }) {
  const a = ta(locale);
  const { session, ready } = useAcademySession();
  if (!ready || session) return null;
  return (
    <section className={`${card} border-accent-200 bg-accent-50/50 p-4`}>
      <h2 className="flex items-center gap-2 text-sm font-semibold text-ink-900">
        <UserRound className="h-4 w-4 text-accent-600" aria-hidden />
        {title ?? a.signInToSave}
      </h2>
      <p className="mt-1.5 text-sm leading-6 text-ink-600">{body ?? a.signInToSaveBody}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => openSignIn('signup')}
          className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-700"
        >
          {a.createAccount}
        </button>
        <button
          type="button"
          onClick={() => openSignIn('signin')}
          className="inline-flex items-center gap-1.5 rounded-[9px] border border-line bg-surface px-3 py-1.5 text-sm text-ink-800 hover:border-ink-300"
        >
          {a.signIn}
        </button>
      </div>
    </section>
  );
}

export function RulesList({ rules, a }: { rules: ExamRules; a: AcademyDict }) {
  return (
    <ul className="flex flex-wrap gap-1.5 text-xs text-ink-700">
      {[
        fmt(a.rulesQuestions, { n: rules.questions }),
        fmt(a.rulesPass, { n: percent(rules.pass_score) }),
        fmt(a.rulesTime, { n: rules.time_limit_minutes }),
        fmt(a.rulesAttempts, { n: rules.max_attempts, h: rules.attempt_window_hours }),
      ].map((r) => (
        <li key={r} className="rounded-md border border-line bg-canvas px-2 py-0.5">
          {r}
        </li>
      ))}
    </ul>
  );
}

/** One-line status of the learner's exam (attempts, next attempt, passed). */
export function ExamStatusLine({ status, locale }: { status: ExamStatus; locale: Locale }) {
  const a = ta(locale);
  if (status.certificate) {
    return (
      <p className="flex items-center gap-1.5 text-sm font-medium text-emerald-700">
        <BadgeCheck className="h-4 w-4" aria-hidden />
        {a.examPassed} &middot; {fmt(a.scoreLabel, { n: percent(status.certificate.score) })}
      </p>
    );
  }
  if (status.open_attempt) {
    return <p className="text-sm text-ink-700">{fmt(a.openAttemptUntil, { time: formatDate(status.open_attempt.expires_at, locale, true) })}</p>;
  }
  return (
    <div className="space-y-0.5 text-sm text-ink-700">
      {status.attempts_left > 0 ? (
        <p>{fmt(a.attemptsLeft, { n: status.attempts_left, m: status.rules.max_attempts })}</p>
      ) : (
        <p>{a.noAttemptsLeft}</p>
      )}
      {status.next_attempt_at && status.attempts_left === 0 && (
        <p className="text-ink-500">{fmt(a.nextAttemptAt, { time: formatDate(status.next_attempt_at, locale, true) })}</p>
      )}
      {status.last_result && <p className="text-ink-500">{fmt(a.lastScore, { n: percent(status.last_result.score) })}</p>}
    </div>
  );
}

/** Exam card (rules + learner status) and, when earned, the certificate card. */
export function ExamCards({ course, locale }: { course: CourseView; locale: Locale }) {
  const a = ta(locale);
  const { session, ready } = useAcademySession();
  const apiCourse = useApiCourse(course.id);
  const [status, setStatus] = useState<ExamStatus | null>(null);
  const token = session?.token ?? null;

  useEffect(() => {
    setStatus(null);
    if (!token) return;
    let alive = true;
    api<ExamStatus>(`/me/exams/${encodeURIComponent(course.id)}`)
      .then((s) => {
        if (alive) setStatus(s);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [token, course.id]);

  const rules = status?.rules ?? apiCourse?.exam ?? null;
  const cert = status?.certificate ?? null;
  const cta = status?.open_attempt ? a.resumeExam : a.goToExam;

  return (
    <>
      <section className={`${card} p-4`} aria-labelledby="exam-card">
        <h2 id="exam-card" className="flex items-center gap-2 text-sm font-semibold text-ink-900">
          <GraduationCap className="h-4 w-4 text-accent-600" aria-hidden />
          {a.examTitle}
        </h2>
        <p className="mt-1.5 text-sm leading-6 text-ink-600">{a.examBlurb}</p>
        {rules && (
          <div className="mt-3">
            <RulesList rules={rules} a={a} />
          </div>
        )}
        {ready && token && status && (
          <div className="mt-3 border-t border-line pt-3">
            <ExamStatusLine status={status} locale={locale} />
          </div>
        )}
        {!cert && (
          <Link
            href={examHref(locale, course.id)}
            className="mt-4 inline-flex items-center gap-1.5 rounded-[9px] border border-line px-3 py-1.5 text-sm font-medium text-ink-800 hover:border-accent-300 hover:text-accent-700"
          >
            {cta}
            <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        )}
      </section>
      {cert && (
        <section className={`${card} border-emerald-200 bg-emerald-50/40 p-4`} aria-labelledby="certificate-card">
          <h2 id="certificate-card" className="flex items-center gap-2 text-sm font-semibold text-ink-900">
            <Award className="h-4 w-4 text-emerald-600" aria-hidden />
            {a.certificate}
          </h2>
          <p className="mt-1.5 text-sm leading-6 text-ink-700">{a.certificateEarned}</p>
          <p className="mt-2 text-xs text-ink-500">
            {a.certificateCode}: <span className="font-mono text-ink-800">{cert.code}</span>
          </p>
          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
            <Link href={certificatesHref(locale)} className="inline-flex items-center gap-1 text-accent-700 hover:underline">
              <Award className="h-3.5 w-3.5" aria-hidden />
              {a.viewCertificates}
            </Link>
            <Link href={verifyHref(locale, cert.code)} className="inline-flex items-center gap-1 text-accent-700 hover:underline">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden />
              {a.verifyPage}
            </Link>
          </div>
        </section>
      )}
    </>
  );
}
