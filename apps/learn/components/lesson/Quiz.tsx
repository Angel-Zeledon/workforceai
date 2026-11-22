'use client';

/**
 * Three-question check at the end of a lesson. Fully client-side: answers
 * are compared with the frontmatter key; the best score is saved to the
 * reader's progress and a perfect score marks the lesson as done.
 */
import { useState } from 'react';
import { CircleCheck, CircleX, RotateCcw } from 'lucide-react';

import { updateLesson, readProgress } from '@/lib/progress';
import type { QuizQuestion } from '@/lib/curriculum';

export interface QuizLabels {
  title: string;
  check: string;
  retry: string;
  correct: string;
  incorrect: string;
  score: string;
}

export function Quiz({ slug, questions, labels }: { slug: string; questions: QuizQuestion[]; labels: QuizLabels }) {
  const [picked, setPicked] = useState<(number | null)[]>(() => questions.map(() => null));
  const [checked, setChecked] = useState(false);
  if (!questions.length) return null;

  const correctCount = questions.filter((q, i) => picked[i] === q.answer).length;
  const allAnswered = picked.every((p) => p !== null);

  const check = () => {
    setChecked(true);
    const score = correctCount / questions.length;
    const prev = readProgress()[slug];
    updateLesson(slug, {
      quiz: Math.max(score, prev?.quiz ?? 0),
      ...(score === 1 ? { done: true } : {}),
    });
  };

  return (
    <section className="mt-12 rounded-[14px] border border-line bg-surface p-5" aria-labelledby={`quiz-${slug}`}>
      <h2 id={`quiz-${slug}`} className="text-base font-semibold text-ink-900">
        {labels.title}
      </h2>
      <ol className="mt-4 space-y-6">
        {questions.map((q, qi) => {
          const name = `quiz-${slug}-${qi}`;
          return (
            <li key={qi}>
              <fieldset>
                <legend className="text-sm font-medium leading-6 text-ink-900">
                  {qi + 1}. {q.q}
                </legend>
                <div className="mt-2 space-y-1.5">
                  {q.options.map((opt, oi) => {
                    const isPicked = picked[qi] === oi;
                    const isAnswer = q.answer === oi;
                    let tone = 'border-line hover:border-ink-300';
                    if (checked && isPicked && isAnswer) tone = 'border-emerald-300 bg-emerald-50';
                    else if (checked && isPicked && !isAnswer) tone = 'border-red-300 bg-red-50';
                    else if (isPicked) tone = 'border-accent-300 bg-accent-50';
                    return (
                      <label
                        key={oi}
                        className={`flex cursor-pointer items-start gap-2.5 rounded-lg border px-3 py-2 text-sm leading-6 text-ink-700 transition-colors ${tone}`}
                      >
                        <input
                          type="radio"
                          name={name}
                          className="mt-1.5 accent-accent-600"
                          checked={isPicked}
                          disabled={checked}
                          onChange={() => setPicked((p) => p.map((v, i) => (i === qi ? oi : v)))}
                        />
                        <span>{opt}</span>
                      </label>
                    );
                  })}
                </div>
                {checked && (
                  <p
                    className={`mt-2 flex items-start gap-1.5 text-sm leading-6 ${
                      picked[qi] === q.answer ? 'text-emerald-700' : 'text-red-700'
                    }`}
                  >
                    {picked[qi] === q.answer ? (
                      <CircleCheck className="mt-1 h-4 w-4 shrink-0" aria-hidden />
                    ) : (
                      <CircleX className="mt-1 h-4 w-4 shrink-0" aria-hidden />
                    )}
                    <span>
                      <strong className="font-medium">{picked[qi] === q.answer ? labels.correct : labels.incorrect}.</strong>{' '}
                      <span className="text-ink-600">{q.explain}</span>
                    </span>
                  </p>
                )}
              </fieldset>
            </li>
          );
        })}
      </ol>
      <div className="mt-6 flex flex-wrap items-center gap-3">
        {!checked ? (
          <button
            type="button"
            onClick={check}
            disabled={!allAnswered}
            className="rounded-[9px] bg-accent-600 px-3.5 py-2 text-sm font-medium text-white transition-colors hover:bg-accent-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {labels.check}
          </button>
        ) : (
          <>
            <span className="text-sm font-medium text-ink-900" role="status">
              {labels.score.replace('{n}', String(correctCount)).replace('{m}', String(questions.length))}
            </span>
            <button
              type="button"
              onClick={() => {
                setChecked(false);
                setPicked(questions.map(() => null));
              }}
              className="inline-flex items-center gap-1.5 rounded-[9px] border border-line px-3 py-1.5 text-sm text-ink-700 hover:border-ink-300"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden />
              {labels.retry}
            </button>
          </>
        )}
      </div>
    </section>
  );
}
