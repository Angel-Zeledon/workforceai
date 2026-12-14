/**
 * /workspaces/:wsId/start — "Start with a question". A short guided path for
 * people who know their business question, not machine learning:
 *
 *   1. pick the question (plain words),
 *   2. bring the data it needs (example, file, shop, or a table already here),
 *   3. run it with the defaults of the existing case / pack / recommender,
 *   4. open the answer on the existing screen (Impact, Uplift, My customers,
 *      Why it changed, Recommendations).
 *
 * Nothing here is a new engine: every call goes to a route the expert pages
 * already use. Progress (ids only) is remembered per user and workspace.
 */
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, CircleAlert, Loader2, TrendingUp } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { agencyApi, runsApi, useCaseTemplatesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { RunStatus } from '@/api/types';
import { AgencyHint } from '@/components/start/AgencyHint';
import { DataStep, type DataChoice } from '@/components/start/DataStep';
import { QuestionCards } from '@/components/start/QuestionCards';
import {
  bestTrialId,
  isQuestionId,
  questionById,
  resultPath,
  startPath,
  type ColumnMap,
  type Question,
  type QuestionId,
} from '@/components/start/questions';
import { buildRecommender, startOwnModel, startTemplateExample } from '@/components/start/startActions';
import { readStartProgress, writeStartProgress, type StartProgress } from '@/components/start/startProgress';
import { Button } from '@/components/ui/Button';
import { buttonClass } from '@/components/ui/buttonStyles';
import { Card } from '@/components/ui/Card';
import { PageHeader } from '@/components/ui/PageHeader';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useAuthStore } from '@/state/auth';

const TERMINAL: RunStatus[] = ['succeeded', 'failed', 'cancelled'];

/** Link query for a page that reads columns from the URL (empty ones left out). */
function query(values: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(values)) if (v) p.set(k, v);
  return p.toString();
}

export function StartFlow() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { t, i18n } = useTranslation('workspaces');
  const lang = i18n.language?.startsWith('es') ? 'es' : 'en';
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const access = useWorkspaceAccess(wsId);
  const canWrite = access.canWrite;

  const qParam = params.get('q');
  const question: Question | null = isQuestionId(qParam) ? questionById(qParam) : null;

  const [progress, setProgress] = useState<StartProgress | null>(() => readStartProgress(userId, wsId));
  const save = (next: StartProgress | null) => {
    setProgress(next);
    writeStartProgress(userId, wsId, next);
  };
  // What is remembered applies to the question on screen only.
  const mine = progress && question && progress.question === question.id ? progress : null;

  const templates = useQuery({
    queryKey: ['use-case-templates', lang],
    queryFn: () => useCaseTemplatesApi.list(lang),
    enabled: !!question?.templateId,
  });
  const template = useMemo(
    () => templates.data?.find((x) => x.id === question?.templateId),
    [templates.data, question?.templateId],
  );

  // Agency mode: the project can be made for one of the agency's clients.
  const agency = useQuery({
    queryKey: ['agency', wsId],
    queryFn: () => agencyApi.overview(wsId),
    enabled: !!wsId && canWrite,
    retry: false,
  });
  const clientId = mine?.clientId ?? progress?.clientId ?? '';

  const pick = (id: QuestionId) => {
    setParams({ q: id });
    save({ question: id, ...(clientId ? { clientId } : {}) });
  };
  const update = (patch: Partial<StartProgress>) => {
    if (!question) return;
    save({ ...(mine ?? { question: question.id }), ...patch });
  };

  const projectName = question ? t(`start.questions.${question.id}.project`) : '';
  const description = question ? t(`start.questions.${question.id}.title`) : '';

  const exampleRun = useMutation({
    mutationFn: () =>
      startTemplateExample(wsId, template!, {
        project: projectName,
        description,
        clientId: clientId || undefined,
      }),
    onSuccess: (r) => update({ runId: r.run.id, dataSourceId: undefined, done: false }),
  });

  const go = useMutation({
    mutationFn: async (choice: DataChoice) => {
      const q = question!;
      const map = choice.map;
      if (q.engine === 'customers') {
        return {
          to: `/workspaces/${wsId}/customers?${query({
            source: choice.dataSourceId,
            tab: 'watch',
            customer: map.customer,
            date: map.date,
            amount: map.amount,
            product: map.product,
          })}`,
        };
      }
      if (q.engine === 'drivers') {
        return {
          to: `/workspaces/${wsId}/datasets/${choice.dataSourceId}/profile?${query({
            tab: 'why',
            metric: map.amount,
            date: map.date,
          })}`,
        };
      }
      if (q.engine === 'recommender') {
        await buildRecommender(wsId, projectName, choice.dataSourceId, map);
        return { to: `/workspaces/${wsId}/deployments?tab=recommender` };
      }
      const started = await startOwnModel(wsId, {
        project: projectName,
        description,
        pipelineName: projectName,
        clientId: clientId || undefined,
        datasetId: choice.datasetId,
        pipeline: choice.pipeline!,
      });
      return { runId: started.run.id };
    },
    onSuccess: (r, choice) => {
      if ('to' in r && r.to) {
        update({ dataSourceId: choice.dataSourceId, map: choice.map, done: true });
        navigate(r.to);
      } else if ('runId' in r && r.runId) {
        update({ dataSourceId: choice.dataSourceId, map: choice.map, runId: r.runId, done: false });
      }
    },
  });

  const step = !question ? 1 : mine?.runId ? 3 : 2;

  return (
    <div className="mx-auto w-full max-w-5xl space-y-5">
      <PageHeader title={t('start.title')} meta={t('start.subtitle')} />

      <ol aria-label={t('start.stepsAria')} className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
        {(['question', 'data', 'answer'] as const).map((s, i) => {
          const n = i + 1;
          const state = n < step ? 'done' : n === step ? 'current' : 'todo';
          return (
            <li
              key={s}
              aria-current={state === 'current' ? 'step' : undefined}
              className={`flex items-center gap-2 ${
                state === 'current'
                  ? 'font-semibold text-ink-900 dark:text-ink-50'
                  : state === 'done'
                    ? 'text-ink-700 dark:text-ink-200'
                    : 'text-ink-400 dark:text-ink-500'
              }`}
            >
              <span
                className={`flex h-5 w-5 items-center justify-center rounded-full text-[11px] ${
                  state === 'todo'
                    ? 'border border-ink-300 dark:border-ink-600'
                    : 'bg-accent-600 text-white'
                }`}
                aria-hidden
              >
                {n}
              </span>
              {t(`start.steps.${s}`)}
            </li>
          );
        })}
      </ol>

      {canWrite && agency.data?.enabled ? (
        <AgencyHint
          wsId={wsId}
          clients={agency.data.clients}
          value={clientId}
          canManage={access.isAdmin}
          onChange={(id) =>
            question
              ? update({ clientId: id || undefined })
              : setProgress((p) => {
                  const next = p ? { ...p, clientId: id || undefined } : p;
                  if (next) writeStartProgress(userId, wsId, next);
                  return next;
                })
          }
        />
      ) : null}

      {!question ? (
        <section aria-labelledby="start-pick" className="space-y-3">
          <h2 id="start-pick" className="text-base font-semibold text-ink-900 dark:text-ink-50">
            <WithHelp id="analysis.startQuestion">{t('start.pickTitle')}</WithHelp>
          </h2>
          <QuestionCards wsId={wsId} onPick={pick} />
          <p className="text-[13px] text-ink-500 dark:text-ink-400">
            {t('start.expertHint')} <HelpTip id="analysis.startUseCase" />{' '}
            <Link className="text-accent-700 hover:underline dark:text-accent-400" to={`/workspaces/${wsId}/use-cases`}>
              {t('start.expertCases')}
            </Link>
          </p>
        </section>
      ) : (
        <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 className="flex items-center gap-2 text-lg font-semibold text-ink-900 dark:text-ink-50">
                <question.icon className="h-5 w-5 text-accent-600" aria-hidden />
                {t(`start.questions.${question.id}.title`)}
              </h2>
              <p className="mt-1 text-[13px] text-ink-600 dark:text-ink-300">
                {t(`start.questions.${question.id}.answer`)}
              </p>
            </div>
            <Link to={startPath(wsId)} className={buttonClass('ghost')}>
              <ArrowLeft className="h-4 w-4" aria-hidden />
              {t('start.otherQuestion')}
            </Link>
          </div>

          {mine?.runId ? (
            <RunStep
              question={question}
              runId={mine.runId}
              treatment={mine.map?.treatment}
              onOpened={() => update({ done: true })}
              onRestart={() => update({ runId: undefined, done: false })}
            />
          ) : (
            <>
              {go.isPending && question.engine === 'recommender' ? (
                // Built inside the request (about a minute): say so, so nobody leaves or clicks again.
                <Card>
                  <div role="status" className="flex items-start gap-3">
                    <Loader2 className="mt-0.5 h-5 w-5 shrink-0 animate-spin text-accent-600" aria-hidden />
                    <div>
                      <p className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('start.recommending.title')}</p>
                      <p className="mt-1 text-[13px] text-ink-600 dark:text-ink-300">{t('start.recommending.hint')}</p>
                    </div>
                  </div>
                </Card>
              ) : null}
              <DataStep
                wsId={wsId}
                question={question}
                template={template}
                dataSourceId={mine?.dataSourceId}
                savedMap={mine?.map}
                canWrite={canWrite}
                busy={go.isPending || exampleRun.isPending}
                error={go.error ?? exampleRun.error}
                onSource={(id) => update({ dataSourceId: id || undefined, map: undefined })}
                onMap={(map: ColumnMap) => update({ map })}
                onUseExample={() => template && exampleRun.mutate()}
                onGo={(choice) => go.mutate(choice)}
              />
            </>
          )}
        </>
      )}
    </div>
  );
}

/** Step 3: the training the flow started, then the way to the answer. */
function RunStep({
  question,
  runId,
  treatment,
  onOpened,
  onRestart,
}: {
  question: Question;
  runId: string;
  treatment?: string;
  onOpened: () => void;
  onRestart: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return q.state.status === 'error' || (s && TERMINAL.includes(s)) ? false : 3000;
    },
  });
  const status = run.data?.status;
  const finished = status === 'succeeded';
  const trials = useQuery({
    queryKey: ['runs', runId, 'trials'],
    queryFn: () => runsApi.trials(runId),
    enabled: finished,
  });
  const best = trials.data ? bestTrialId(trials.data.items) : null;
  const answer = resultPath(question, runId, best) + (treatment && best && question.engine === 'uplift' ? `&treatment=${encodeURIComponent(treatment)}` : '');

  if (run.isError) {
    return (
      <Card>
        <p role="alert" className="text-[13px] text-danger-600">
          {errorMessage(run.error)}
        </p>
        <Button className="mt-3" onClick={onRestart}>
          {t('start.run.again')}
        </Button>
      </Card>
    );
  }

  if (!status || !TERMINAL.includes(status)) {
    return (
      <Card>
        <div role="status" className="flex items-start gap-3">
          <Loader2 className="mt-0.5 h-5 w-5 shrink-0 animate-spin text-accent-600" aria-hidden />
          <div>
            <p className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('start.run.working')}</p>
            <p className="mt-1 text-[13px] text-ink-600 dark:text-ink-300">{t('start.run.workingHint')}</p>
            <Link className="mt-2 inline-block text-[13px] text-accent-700 hover:underline dark:text-accent-400" to={`/runs/${runId}`}>
              {t('start.run.watch')}
            </Link>
          </div>
        </div>
      </Card>
    );
  }

  if (!finished) {
    return (
      <Card>
        <div role="alert" className="flex items-start gap-3">
          <CircleAlert className="mt-0.5 h-5 w-5 shrink-0 text-danger-600" aria-hidden />
          <div>
            <p className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('start.run.failed')}</p>
            <p className="mt-1 text-[13px] text-ink-600 dark:text-ink-300">{t('start.run.failedHint')}</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Link className={buttonClass('secondary')} to={`/runs/${runId}`}>
                {t('start.run.details')}
              </Link>
              <Button onClick={onRestart}>{t('start.run.again')}</Button>
            </div>
          </div>
        </div>
      </Card>
    );
  }

  return (
    <Card header={t('start.run.readyTitle')}>
      <p className="text-[13px] text-ink-700 dark:text-ink-200">{t(`start.questions.${question.id}.next`)}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Link className={buttonClass('primary')} to={answer} onClick={onOpened}>
          {t(question.engine === 'uplift' ? 'start.run.openUplift' : 'start.run.openImpact')}
          <ArrowRight className="h-4 w-4" aria-hidden />
        </Link>
        {question.id === 'sales' ? (
          <Link className={buttonClass('secondary')} to={`/runs/${runId}?tab=forecast`} onClick={onOpened}>
            <TrendingUp className="h-4 w-4" aria-hidden />
            {t('start.run.openForecast')}
          </Link>
        ) : null}
        <Button variant="ghost" onClick={onRestart}>
          {t('start.run.otherData')}
        </Button>
      </div>
    </Card>
  );
}
