/**
 * Inline /predict tester for a single deployment.
 *
 * Contract (services/api/pycaret_server/api/deployments.py § predict):
 *   POST /api/v1/deployments/{slug}/predict
 *   body: {"rows": [{col1: v1, col2: v2, ...}, ...]}
 *   response: {predictions: [{index, prediction}], latency_ms, ...}
 *
 * The textarea is pre-seeded with a real holdout row from the dataset
 * the underlying pipeline was trained on (via
 * GET /pipelines/:id/input-schema), labelled as an example. Nothing is
 * seeded without a schema: a made-up row could be sent to an unrelated model.
 * Send stays disabled until the schema has loaded and while the deployment
 * is not active.
 */

import { HelpTip } from '@/components/ui/HelpTip';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { deploymentsApi, pipelinesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { formatFixed } from '@/i18n/format';
import { parseRows } from '@/components/deploy/rowsInput';
import { isImageEndpoint } from '@/components/deploy/endpoint.helpers';
import { ImagePredictTester } from '@/components/deploy/ImagePredictTester';
import { TextPredictTester } from '@/components/deploy/TextPredictTester';
import { ContributionBars } from '@/components/rai/ContributionBars';
import { ExplanationErrorNote } from '@/components/rai/ExplanationErrorNote';
import { Checkbox } from '@/components/ui/Checkbox';
import type { ExplanationInfo, ExplanationItem } from '@/api/rai';

const PROBLEM_KEY = {
  json: 'tester.jsonError',
  notRows: 'tester.problem_notRows',
  empty: 'tester.problem_empty',
  notObjects: 'tester.problem_notObjects',
} as const;

export interface PredictTesterProps {
  endpointSlug: string;
  /** With it, a photo classifier gets the photo tester instead of the rows box. */
  deploymentId?: string;
  /** Linked pipeline id; when present we fetch its input-schema and seed
   *  the textarea with a real holdout row instead of the iris fallback. */
  pipelineId?: string | null;
  /** False when the deployment is not serving: Send is disabled with a notice. */
  active?: boolean;
}

export function PredictTester(props: PredictTesterProps) {
  // Same query (and cache entry) as the "Use this endpoint" card.
  const info = useQuery({
    queryKey: ['deployments', props.deploymentId, 'endpoint'],
    queryFn: () => deploymentsApi.endpoint(props.deploymentId as string),
    enabled: !!props.deploymentId,
  });
  if (isImageEndpoint(info.data)) {
    return (
      <ImagePredictTester
        endpointSlug={props.endpointSlug}
        active={props.active ?? true}
        limits={info.data?.image_limits ?? { max_images: 1, max_image_mb: 8 }}
      />
    );
  }
  if (info.data?.input_kind === 'text' && info.data.text_column) {
    return (
      <TextPredictTester
        endpointSlug={props.endpointSlug}
        column={info.data.text_column}
        maxChars={info.data.text_limits?.max_chars ?? 2000}
        active={props.active ?? true}
      />
    );
  }
  return <RowsPredictTester {...props} />;
}

function RowsPredictTester({ endpointSlug, pipelineId, active = true }: PredictTesterProps) {
  const { t } = useTranslation('deploy');
  const { t: tr } = useTranslation('rai');
  const [explain, setExplain] = useState(false);
  const schema = useQuery({
    queryKey: ['pipelines', pipelineId, 'input-schema'],
    queryFn: () => pipelinesApi.inputSchema(pipelineId!),
    enabled: !!pipelineId,
    staleTime: 5 * 60 * 1000,
  });

  const seedJson = useMemo(() => {
    if (schema.data?.sample_row && Object.keys(schema.data.sample_row).length > 0) {
      return JSON.stringify([schema.data.sample_row], null, 2);
    }
    if (schema.data?.columns && schema.data.columns.length > 0) {
      const row: Record<string, unknown> = {};
      for (const c of schema.data.columns) row[c.name] = '';
      return JSON.stringify([row], null, 2);
    }
    return '';
  }, [schema.data]);

  const [text, setText] = useState(seedJson);
  // The user's own edits are never overwritten by a late-arriving schema.
  const edited = useRef(false);

  // Re-seed when the schema arrives after first paint (or the user
  // navigates between deployments backed by different pipelines).
  const lastPipeline = useRef(pipelineId);
  useEffect(() => {
    const switched = lastPipeline.current !== pipelineId;
    lastPipeline.current = pipelineId;
    if (edited.current && !switched) return;
    edited.current = false;
    setText(seedJson);
  }, [seedJson, pipelineId]);

  const predict = useMutation({
    mutationFn: () => {
      const parsed = parseRows(text);
      // Never surface the browser's (English) SyntaxError text.
      if (!parsed.ok) throw new Error(t(PROBLEM_KEY[parsed.problem]));
      return deploymentsApi.predict(endpointSlug, explain ? { rows: parsed.rows, explain: true } : { rows: parsed.rows });
    },
  });

  const handleChange = (next: string) => {
    edited.current = true;
    setText(next);
  };
  // Live hint only; the same parse runs again on send. A blank box is not an
  // error yet (the example hint is showing), it just cannot be sent.
  const problem = useMemo(() => {
    if (!text.trim()) return null;
    const parsed = parseRows(text);
    return parsed.ok ? null : parsed.problem;
  }, [text]);
  const parseError = problem !== null;

  const schemaPending = !!pipelineId && schema.isPending && !schema.isError;
  const canSend = active && !schemaPending && !parseError && !!text.trim() && !predict.isPending;

  return (
    <div className="card space-y-4">
      <h2 className="text-sm font-medium text-ink-900 dark:text-ink-100">{t('tester.title')}</h2>

      <div>
        <div className="mb-1 flex items-center gap-1">
<label className="field" htmlFor="rows">{t('tester.rowsLabel')}</label>
<HelpTip id="deploy.jsonRows" />
</div>
        <textarea
          id="rows"
          rows={10}
          className="input font-mono text-xs"
          value={text}
          onChange={(e) => handleChange(e.target.value)}
          spellCheck={false}
          placeholder={t('tester.placeholder')}
        />
        {problem && (
          <p role="alert" className="hint text-danger-700 dark:text-danger-400 mt-1">
            {t(PROBLEM_KEY[problem])}
          </p>
        )}
        {seedJson && text === seedJson && (
          <p className="hint mt-1">{t('tester.exampleNote')}</p>
        )}
        <p className="hint mt-1">
          {schema.data?.columns?.length
            ? schema.data.target
              ? t('tester.featuresExpectedTarget', {
                  count: schema.data.columns.length,
                  target: schema.data.target,
                })
              : t('tester.featuresExpected', { count: schema.data.columns.length })
            : t('tester.rowsHint')}
        </p>
      </div>

      <div className="flex items-center gap-2">
        <Checkbox checked={explain} onChange={setExplain} aria-label={tr('tester.explain')} />
        <span className="text-[13px] text-ink-800 dark:text-ink-100">{tr('tester.explain')}</span>
        <HelpTip id="deploy.explainPredictions" />
      </div>
      {explain && <p className="hint -mt-2">{tr('tester.explainHint')}</p>}

      {!active && (
        <p role="status" className="hint text-warn-700 dark:text-warn-400">
          {t('tester.inactive')}
        </p>
      )}
      {predict.error && <p className="error">{errorMessage(predict.error)}</p>}

      <button
        className="btn-primary w-full"
        disabled={!canSend}
        onClick={() => predict.mutate()}
      >
        {predict.isPending ? t('tester.sending') : t('tester.send')}
      </button>

      {predict.data && (
        <section className="space-y-3">
          <div className="flex items-center justify-between text-sm">
            <span className="font-medium text-ink-900 dark:text-ink-100">{t('tester.response')}</span>
            <span className="font-mono text-xs text-ink-500 tabular-nums">
              <Trans
                t={t}
                i18nKey="tester.responseMeta"
                values={{ latency: formatFixed(predict.data.latency_ms, 1) }}
                components={{
                  id: (
                    <span title={predict.data.request_id}>
                      {predict.data.request_id.slice(0, 8)}…
                    </span>
                  ),
                }}
              />
            </span>
          </div>
          <PredictionResults predictions={predict.data.predictions} />
          <ExplanationResults
            predictions={predict.data.predictions}
            info={predict.data.explanation_info}
            error={predict.data.explanation_error}
          />
        </section>
      )}
    </div>
  );
}

/** The reasons behind the first rows (only with the Explain box ticked). */
function ExplanationResults({
  predictions,
  info,
  error,
}: {
  predictions: Array<{ index: number; explanation?: ExplanationItem }>;
  info?: ExplanationInfo;
  error?: { code: string; detail?: string };
}) {
  const { t } = useTranslation('rai');
  if (error) return <ExplanationErrorNote error={error} />;
  const explained = predictions.filter((p) => p.explanation);
  if (explained.length === 0) return null;
  return (
    <div className="space-y-2" data-testid="predict-explanations">
      <h3 className="text-sm font-medium text-ink-900 dark:text-ink-100">{t('tester.reasonsTitle')}</h3>
      {info && (
        <p className="hint">
          {info.truncated
            ? t('tester.explainedSome', { done: info.rows_explained, total: info.rows })
            : t('tester.explainedAll', { count: info.rows_explained })}
        </p>
      )}
      {explained.map((p) => (
        <details key={p.index} className="rounded-lg border border-ink-200 px-3 py-2 dark:border-ink-800" open={explained.length === 1}>
          <summary className="cursor-pointer text-[13px] font-medium text-ink-800 dark:text-ink-100">
            {t('tester.rowSummary', { n: p.index })}
          </summary>
          <div className="mt-2">
            <ContributionBars item={p.explanation!} probability={p.explanation!.class !== null} />
          </div>
        </details>
      ))}
    </div>
  );
}

/**
 * Render the predictions table, with a per-class probability bar set
 * inline on each row for classification deployments. Single source of
 * truth so trial-detail and deployment-detail render the same way.
 */
function PredictionResults({
  predictions,
}: {
  predictions: Array<{
    index: number;
    prediction: unknown;
    probabilities?: Record<string, number>;
  }>;
}) {
  const { t } = useTranslation('deploy');
  // Stable column order for class labels — pulled from the first row that
  // exposes probabilities. All rows share the same classes (sklearn's
  // contract) so we don't need to merge keys across rows.
  const classes = predictions.find((p) => p.probabilities)?.probabilities
    ? Object.keys(predictions.find((p) => p.probabilities)!.probabilities!)
    : null;

  return (
    <div className="card p-0 overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
            <tr>
              <th className="px-3 py-2 text-left font-medium w-12">#</th>
              <th className="px-3 py-2 text-left font-medium">{t('tester.colPrediction')}</th>
              {classes &&
                classes.map((c) => (
                  <th
                    key={c}
                    className="px-3 py-2 text-right font-medium tabular-nums"
                    title={t('tester.probaTitle', { label: c })}
                  >
                    {t('tester.probaHeader', { label: c })}
                  </th>
                ))}
            </tr>
          </thead>
          <tbody>
            {predictions.map((p) => {
              const proba = p.probabilities;
              const top =
                proba && classes
                  ? classes.reduce(
                      (acc, c) => (proba[c] > acc.v ? { c, v: proba[c] } : acc),
                      { c: classes[0], v: proba[classes[0]] ?? 0 },
                    )
                  : null;
              return (
                <tr
                  key={p.index}
                  className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                >
                  <td className="px-3 py-2 font-mono text-xs tabular-nums text-ink-500">
                    {p.index}
                  </td>
                  <td className="px-3 py-2 font-mono text-sm text-ink-900 dark:text-ink-50">
                    {typeof p.prediction === 'object'
                      ? JSON.stringify(p.prediction)
                      : String(p.prediction)}
                  </td>
                  {classes &&
                    classes.map((c) => {
                      const v = proba?.[c];
                      const isTop = top && top.c === c;
                      return (
                        <td
                          key={c}
                          className="px-3 py-2 text-right font-mono tabular-nums"
                        >
                          {typeof v === 'number' ? (
                            <span className="inline-flex items-center gap-2 justify-end">
                              <span
                                className="h-1 w-12 rounded-full bg-ink-100 dark:bg-ink-800 overflow-hidden"
                                aria-hidden
                              >
                                <span
                                  className={`block h-full ${isTop ? 'bg-success-500' : 'bg-accent-500'}`}
                                  style={{ width: `${Math.max(2, v * 100)}%` }}
                                />
                              </span>
                              <span
                                className={
                                  isTop
                                    ? 'text-success-700 dark:text-success-400 font-semibold'
                                    : 'text-ink-700 dark:text-ink-300'
                                }
                              >
                                {formatFixed(v, 3)}
                              </span>
                            </span>
                          ) : (
                            <span className="text-ink-500 dark:text-ink-400">—</span>
                          )}
                        </td>
                      );
                    })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
