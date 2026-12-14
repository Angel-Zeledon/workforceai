/**
 * Test tab of a deployment: the payload contract (the columns the model reads,
 * with an example body) and a dry run, which validates and scores a payload
 * through the real route but records nothing: no log row, counters, metrics,
 * challenger or shadow copy. A model file that fails its signature check is
 * said plainly instead of as a generic failure.
 */
import { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { FlaskConical, ShieldAlert } from 'lucide-react';
import { deploymentsApi } from '@/api/endpoints';
import { deployDryRunApi, type DryRunResponse } from '@/api/deployDryRun';
import { errorMessage, parseApiError } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatDecimal, formatFixed, formatPercent } from '@/i18n/format';
import { modelSummary } from './modelIdentity';
import { parsePayload, topClass } from './dryRun.helpers';

export interface DryRunPanelProps {
  deploymentId: string;
  endpointSlug: string;
  active: boolean;
}

const PROBLEM_KEY = {
  json: 'dryRun.problem.json',
  notObject: 'dryRun.problem.notObject',
  noRows: 'dryRun.problem.noRows',
  badValues: 'dryRun.problem.badValues',
  empty: 'dryRun.problem.empty',
} as const;

function shown(v: unknown): string {
  if (typeof v === 'number') return formatDecimal(v, 4);
  if (v === null || v === undefined) return '—';
  return typeof v === 'object' ? JSON.stringify(v) : String(v);
}

export function DryRunPanel({ deploymentId, endpointSlug, active }: DryRunPanelProps) {
  const { t } = useTranslation('deploy');
  const info = useQuery({
    queryKey: ['deployments', deploymentId, 'endpoint'],
    queryFn: () => deploymentsApi.endpoint(deploymentId),
  });
  const example = info.data ? JSON.stringify(info.data.example_request, null, 2) : '';
  const [text, setText] = useState('');
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (!touched && example) setText(example);
  }, [example, touched]);
  const [problem, setProblem] = useState<keyof typeof PROBLEM_KEY | null>(null);

  const run = useMutation<DryRunResponse, unknown, Record<string, unknown>>({
    mutationFn: (body) => deployDryRunApi.dryRun(endpointSlug, body),
  });

  const rowsKind = !info.data || !info.data.input_kind || info.data.input_kind !== 'image';
  const code = run.error ? parseApiError(run.error).code : undefined;
  const integrity = code === 'artifact_integrity_failed';

  function submit() {
    const res = parsePayload(text);
    if (!res.ok) {
      setProblem(res.problem);
      return;
    }
    setProblem(null);
    run.mutate(res.body);
  }

  const d = run.data;
  return (
    <Card
      header={
        <>
          <FlaskConical className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.dryRun">{t('dryRun.title')}</WithHelp>
        </>
      }
    >
      <p className="text-sm text-ink-600 dark:text-ink-300">{t('dryRun.lead')}</p>

      <section aria-labelledby="dry-contract" className="mt-4 space-y-2">
        <h3 id="dry-contract" className="flex items-center gap-1 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('dryRun.contract')} <HelpTip id="deploy.payloadContract" />
        </h3>
        {info.isLoading ? <p className="text-sm text-ink-500">{t('dryRun.loading')}</p> : null}
        {info.isError ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(info.error)}</p> : null}
        {info.data && info.data.columns.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" aria-label={t('dryRun.contract')}>
              <thead className="text-left text-xs text-ink-500 dark:text-ink-400">
                <tr>
                  <th className="px-2 py-1 font-medium">{t('dryRun.col.name')}</th>
                  <th className="px-2 py-1 font-medium">{t('dryRun.col.type')}</th>
                </tr>
              </thead>
              <tbody>
                {info.data.columns.map((c) => (
                  <tr key={c.name} className="border-t border-ink-100 dark:border-ink-800">
                    <td className="px-2 py-1 font-mono text-xs" data-i18n-ignore>{c.name}</td>
                    <td className="px-2 py-1 font-mono text-xs text-ink-600 dark:text-ink-300" data-i18n-ignore>{c.dtype}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {info.data?.target ? <p className="text-xs text-ink-500 dark:text-ink-400">{t('dryRun.targetNote', { target: info.data.target })}</p> : null}
        {info.data && !rowsKind ? <p className="text-sm text-ink-600 dark:text-ink-300">{t('dryRun.imageNote')}</p> : null}
      </section>

      {rowsKind ? (
        <section aria-labelledby="dry-body" className="mt-4 space-y-2">
          <h3 id="dry-body" className="flex items-center gap-1 text-sm font-semibold text-ink-900 dark:text-ink-50">
            {t('dryRun.body')} <HelpTip id="deploy.dryRunBody" />
          </h3>
          <textarea
            className="input min-h-[10rem] w-full font-mono text-xs"
            aria-label={t('dryRun.body')}
            data-i18n-ignore
            spellCheck={false}
            value={text}
            onChange={(e) => {
              setTouched(true);
              setText(e.target.value);
            }}
          />
          {problem ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{t(PROBLEM_KEY[problem])}</p> : null}
          {!active ? <p className="text-sm text-warn-700 dark:text-warn-400">{t('dryRun.inactive')}</p> : null}
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" onClick={submit} disabled={!active || run.isPending || !text.trim()}>
              {run.isPending ? t('dryRun.running') : t('dryRun.run')}
            </Button>
            <Button
              onClick={() => {
                setTouched(true);
                setText(example);
                setProblem(null);
              }}
              disabled={!example}
            >
              {t('dryRun.useExample')}
            </Button>
            <span className="text-xs text-ink-500 dark:text-ink-400">{t('dryRun.noTrace')}</span>
          </div>
        </section>
      ) : null}

      <div className="mt-4" aria-live="polite">
        {run.isError ? (
          integrity ? (
            <div role="alert" className="flex gap-2 rounded-lg border border-danger-300 bg-danger-50 p-3 text-sm text-danger-800 dark:border-danger-800 dark:bg-danger-950/30 dark:text-danger-200">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <div>
                <p className="flex items-center gap-1 font-semibold">
                  {t('dryRun.integrityTitle')} <HelpTip id="deploy.artifactIntegrity" />
                </p>
                <p className="mt-1">{errorMessage(run.error)}</p>
                <p className="mt-1 text-xs">{t('dryRun.integrityHint')}</p>
              </div>
            </div>
          ) : (
            <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(run.error)}</p>
          )
        ) : null}
        {d ? (
          <div className="space-y-3" data-testid="dry-run-result">
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <span className="pill-accent">{t('dryRun.badge')}</span>
              {d.latency_ms != null ? <span className="text-ink-600 dark:text-ink-300">{t('logs.latency', { value: formatFixed(d.latency_ms, 1) })}</span> : null}
              {d.model ? <span className="text-ink-600 dark:text-ink-300" data-i18n-ignore>{modelSummary(t, d.model)}</span> : null}
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-sm" aria-label={t('dryRun.result')}>
                <thead className="text-left text-xs text-ink-500 dark:text-ink-400">
                  <tr>
                    <th className="px-2 py-1 font-medium">#</th>
                    <th className="px-2 py-1 font-medium">{t('tester.colPrediction')}</th>
                    <th className="px-2 py-1 font-medium">{t('dryRun.col.confidence')}</th>
                  </tr>
                </thead>
                <tbody>
                  {d.predictions.map((p) => {
                    const top = topClass(p.probabilities);
                    return (
                      <tr key={p.index} className="border-t border-ink-100 dark:border-ink-800">
                        <td className="px-2 py-1">{p.index}</td>
                        <td className="px-2 py-1 font-mono text-xs" data-i18n-ignore>{shown(p.prediction)}</td>
                        <td className="px-2 py-1 font-mono text-xs" data-i18n-ignore>
                          {top ? `${top.label} · ${formatPercent(top.p)}` : '—'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {d.ignored_columns && d.ignored_columns.length > 0 ? (
              <p className="text-sm text-warn-700 dark:text-warn-400">
                {t('dryRun.ignored', { columns: d.ignored_columns.join(', ') })} <HelpTip id="deploy.ignoredColumns" />
              </p>
            ) : null}
            {d.column_mapping && Object.keys(d.column_mapping).length > 0 ? (
              <p className="text-xs text-ink-600 dark:text-ink-300">
                {t('dryRun.mapping')}{' '}
                <span className="font-mono" data-i18n-ignore>
                  {Object.entries(d.column_mapping).map(([h, c]) => `${h} → ${c}`).join(', ')}
                </span>
              </p>
            ) : null}
            <p className="text-xs text-ink-500 dark:text-ink-400">
              {t('dryRun.requestId')} <span className="font-mono" data-i18n-ignore>{d.request_id}</span>
            </p>
          </div>
        ) : null}
      </div>
    </Card>
  );
}
