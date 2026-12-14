/**
 * Last stage of the pipeline editor: a summary of everything (each part one
 * click away), check, and train. What is wrong is said in words, with a
 * button to the place that fixes it.
 */

import type { ReactNode } from 'react';
import { Check, CircleAlert, Play } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { PipelineSpecStep } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { usePreflightStore } from './preflight/preflightStore';
import type { StageKey } from './stageBar.helpers';
import type { OpText } from './useOpText';
import { HelpTip } from '@/components/ui/HelpTip';

export interface ReviewStageProps {
  dataset: string;
  target: string | null;
  steps: PipelineSpecStep[];
  text: OpText;
  /** Names of the models that will be trained. */
  models: string[];
  /** Message per step that would fail. */
  problems: Record<string, string>;
  /** Other errors of the last check (not tied to a step on screen). */
  otherErrors: string[];
  /** Result of the last check: columns left, or null when not checked. */
  validColumns: number | null;
  checking: boolean;
  checkError: string | null;
  onCheck: () => void;
  training: boolean;
  /** A run of this pipeline is already running: a second one is not started from here. */
  runInFlight?: boolean;
  trainError: string | null;
  /** Why training is not possible yet, in words. */
  blocker: string | null;
  onTrain: () => void;
  dirty: boolean;
  onGo: (stage: StageKey) => void;
  onOpenStep: (stepId: string) => void;
  /** The data doctor (compact: serious problems open it). */
  doctor?: ReactNode;
  /** The check on the real data (`PreflightPanel`). */
  preflight?: ReactNode;
  /** Where to train (`ComputeTargetPicker`). */
  compute?: ReactNode;
  /** Time and cost before launching (`RunEstimateCard`). */
  estimate?: ReactNode;
  /** Opens the Results step; left out when nothing was trained. */
  onResults: (() => void) | null;
  children?: ReactNode;
}

export function ReviewStage({
  dataset,
  target,
  steps,
  text,
  models,
  problems,
  otherErrors,
  validColumns,
  checking,
  checkError,
  onCheck,
  training,
  runInFlight = false,
  trainError,
  blocker,
  onTrain,
  dirty,
  onGo,
  onOpenStep,
  doctor,
  preflight,
  compute,
  estimate,
  onResults,
  children,
}: ReviewStageProps) {
  const { t } = useTranslation('studio');
  const { t: tErrors } = useTranslation('errors');
  const refused = usePreflightStore((s) => s.blocks);
  const active = steps.filter((s) => s.enabled);
  const bad = steps.map((s, i) => ({ s, i })).filter(({ s }) => problems[s.id]);
  return (
    <section aria-labelledby="review-stage-title">
      <div className="flex items-center gap-1.5">
      <h2
        id="review-stage-title"
        tabIndex={-1}
        data-stage-heading
        className="text-[17px] font-semibold text-ink-900 focus:outline-none dark:text-ink-50"
      >
        {t('reviewStage.title')}
      </h2>
      <HelpTip id="studio.reviewStage" />
      </div>
      <p className="mt-0.5 text-[13px] text-ink-600 dark:text-ink-300">{t('reviewStage.lead')}</p>

      <ul className="mt-3 divide-y divide-[#ececef] rounded-[12px] border border-[#ececef] bg-white dark:divide-ink-800 dark:border-ink-800 dark:bg-ink-900">
        <Part label={t('reviewStage.dataset')}>
          <span className="font-semibold">{dataset}</span>
          {target && (
            <span className="text-ink-500 dark:text-ink-400">
              {' · '}
              {t('reviewStage.predicts', { target })}
            </span>
          )}
        </Part>
        <Part label={t('stages.names.columns')} stage="columns" onGo={onGo}>
          {active.length === 0 ? (
            t('reviewStage.noSteps')
          ) : (
            <span className="flex flex-wrap gap-1.5">
              {active.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => onOpenStep(s.id)}
                  aria-label={t('stepList.open', {
                    index: steps.indexOf(s) + 1,
                    name: text.name(s),
                  })}
                  className={`rounded-[8px] border px-2 py-0.5 text-[12.5px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
                    problems[s.id]
                      ? 'border-danger-300 bg-danger-50 text-danger-700 dark:border-danger-500/50 dark:bg-danger-500/10 dark:text-danger-300'
                      : 'border-ink-200 bg-ink-50 text-ink-800 hover:border-accent-500 dark:border-ink-700 dark:bg-ink-800 dark:text-ink-100'
                  }`}
                >
                  {steps.indexOf(s) + 1}. {text.name(s)}
                </button>
              ))}
            </span>
          )}
        </Part>
        <Part label={t('stages.names.models')} stage="models" onGo={onGo}>
          {models.length === 0 ? (
            <span className="text-danger-700 dark:text-danger-400">{t('reviewStage.noModels')}</span>
          ) : (
            models.join(', ')
          )}
        </Part>
      </ul>

      {bad.length + otherErrors.length > 0 && (
        <div
          role="alert"
          className="mt-3 rounded-[12px] border border-danger-200 bg-danger-50 px-4 py-3 text-[13px] text-danger-800 dark:border-danger-500/30 dark:bg-danger-500/10 dark:text-danger-300"
        >
          <p className="flex items-center gap-2 font-semibold">
            <CircleAlert size={15} aria-hidden />
            {t('reviewStage.invalid', { count: bad.length + otherErrors.length })}
          </p>
          <ul className="mt-2 space-y-1.5">
            {bad.map(({ s, i }) => (
              <li key={s.id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span>
                  <span className="font-medium">
                    {i + 1}. {text.name(s)}
                  </span>{' '}
                  {problems[s.id]}
                </span>
                <button
                  type="button"
                  onClick={() => onOpenStep(s.id)}
                  className="font-semibold underline underline-offset-2"
                >
                  {t('reviewStage.openStep', { index: i + 1 })}
                </button>
              </li>
            ))}
            {otherErrors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      {bad.length + otherErrors.length === 0 && validColumns !== null && (
        <p
          role="status"
          className="mt-3 flex items-center gap-2 rounded-[12px] border border-success-200 bg-success-50 px-4 py-2.5 text-[13px] font-medium text-success-800 dark:border-success-500/30 dark:bg-success-500/10 dark:text-success-300"
        >
          <Check size={15} aria-hidden />
          {t('reviewStage.valid', { count: validColumns })}
        </p>
      )}
      {doctor && <div className="mt-3">{doctor}</div>}
      {preflight}
      {checkError && <p className="error mt-3 !text-[13px]">{checkError}</p>}
      {trainError && (
        <p role="alert" className="error mt-3 !text-[13px]">
          {trainError}
        </p>
      )}

      {compute}
      {estimate}
      {!blocker && dirty && !runInFlight && (
        <p data-testid="train-saves" className="mt-4 text-[13px] text-ink-600 dark:text-ink-300">
          {t('reviewStage.saves')}
        </p>
      )}
      <div className={`${!blocker && dirty && !runInFlight ? 'mt-2' : 'mt-4'} flex flex-wrap items-center gap-2`}>
        <Button
          variant="primary"
          icon={Play}
          className="!px-5 !py-2.5 !text-[14px]"
          disabled={training || runInFlight || blocker !== null || refused > 0}
          aria-describedby={blocker ? 'train-blocker' : refused > 0 ? 'train-refused' : undefined}
          onClick={onTrain}
        >
          {training
            ? t('reviewStage.starting')
            : runInFlight
              ? t('reviewStage.running')
              : t('reviewStage.train', { count: models.length })}
        </Button>
        <Button disabled={checking} onClick={onCheck} className="!py-2.5">
          {checking ? t('reviewStage.checking') : t('reviewStage.check')}
        </Button>
        {onResults && (
          <Button variant="ghost" className="!py-2.5" onClick={onResults}>
            {t('reviewStage.latest')}
          </Button>
        )}
      </div>
      {!blocker && refused > 0 && (
        <p id="train-refused" className="mt-2 text-[13px] text-ink-600 dark:text-ink-300">
          {tErrors('preflight.fixFirst', { count: refused })}
        </p>
      )}
      {blocker ? (
        <p id="train-blocker" className="mt-2 text-[13px] text-ink-600 dark:text-ink-300">
          {blocker}{' '}
          <button
            type="button"
            onClick={() => onGo('models')}
            className="font-semibold text-accent-700 underline-offset-2 hover:underline dark:text-accent-300"
          >
            {t('reviewStage.goModels')}
          </button>
        </p>
      ) : null}
      {children}
    </section>
  );
}

function Part({
  label,
  stage,
  onGo,
  children,
}: {
  label: string;
  stage?: StageKey;
  onGo?: (stage: StageKey) => void;
  children: ReactNode;
}) {
  const { t } = useTranslation('studio');
  return (
    <li className="flex items-start gap-3 px-4 py-3">
      <div className="flex min-w-0 flex-1 flex-col gap-x-4 gap-y-1 sm:flex-row sm:items-start">
        <p className="w-28 shrink-0 pt-0.5 text-[13px] text-ink-500 dark:text-ink-400">{label}</p>
        <div className="min-w-0 flex-1 pt-0.5 text-[13.5px] text-ink-900 dark:text-ink-50">
          {children}
        </div>
      </div>
      {stage && onGo && (
        <button
          type="button"
          onClick={() => onGo(stage)}
          aria-label={t('reviewStage.changeAria', { stage: label })}
          className="shrink-0 rounded-[8px] px-2 py-1 text-[13px] font-medium text-accent-700 hover:bg-accent-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-accent-300 dark:hover:bg-accent-500/10"
        >
          {t('reviewStage.change')}
        </button>
      )}
    </li>
  );
}
