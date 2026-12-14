/**
 * "Compare with another run": what changed between this run and another run of
 * the same experiment (dataset, features, hyperparameters, other settings,
 * seed) and how the main metric moved. The order of the causes is a heuristic
 * of the server, said so on screen. Read only.
 */
import { useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ArrowRightLeft } from 'lucide-react';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { runInsightsApi, type DiffArea, type MappingDiff, type RunDiff } from '@/api/runInsights';
import { HelpField } from '@/components/HelpField';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger, formatPercent } from '@/i18n/format';
import { diffValue, directionTone, metricOf, signed, visibleAreas } from './rundiff.helpers';

export interface RunDiffPanelProps {
  runId: string;
  experimentId: string | null | undefined;
  /** Run to compare with when the panel opens. */
  defaultOtherId?: string | null;
}

const AREA_HELP: Record<DiffArea, HelpId> = {
  dataset: 'runs.runDiffDataset',
  features: 'runs.runDiffFeatures',
  hyperparameters: 'runs.runDiffHyper',
  config: 'runs.runDiffConfig',
  seed: 'runs.runDiffSeed',
};

function Table({ head, rows, label }: { head: string[]; rows: ReactNode[][]; label: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" aria-label={label}>
        <thead className="text-left text-xs text-ink-500 dark:text-ink-400">
          <tr>
            {head.map((h) => (
              <th key={h} className="px-2 py-1 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, i) => (
            <tr key={i} className="border-t border-ink-100 dark:border-ink-800">
              {cells.map((c, j) => (
                <td key={j} className="px-2 py-1 align-top font-mono text-xs text-ink-800 dark:text-ink-100">
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MappingTable({ diff, label }: { diff: MappingDiff; label: string }) {
  const { t } = useTranslation('runs');
  const head = [t('rundiff.col.setting'), t('rundiff.col.base'), t('rundiff.col.other')];
  const rows: ReactNode[][] = [
    ...diff.changed.map((c) => [c.key, diffValue(c.old), diffValue(c.new)]),
    ...diff.added.map((c) => [c.key, <em key="a">{t('rundiff.notSet')}</em>, diffValue(c.value)]),
    ...diff.removed.map((c) => [c.key, diffValue(c.value), <em key="r">{t('rundiff.notSet')}</em>]),
  ];
  return <Table head={head} rows={rows} label={label} />;
}

function Section({ area, children }: { area: DiffArea; children: ReactNode }) {
  const { t } = useTranslation('runs');
  const help = AREA_HELP[area];
  return (
    <section aria-labelledby={`rd-${area}`} className="space-y-2">
      <h4 id={`rd-${area}`} className="flex items-center gap-1 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t(`rundiff.area.${area}`)}
        <HelpTip id={help} />
      </h4>
      {children}
    </section>
  );
}

function DiffBody({ diff }: { diff: RunDiff }) {
  const { t } = useTranslation('runs');
  const metric = metricOf(diff);
  const areas = visibleAreas(diff);
  return (
    <div className="space-y-5" data-testid="run-diff-body">
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
          <p className="flex items-center gap-1 text-xs font-medium text-ink-500 dark:text-ink-400">
            <WithHelp id="runs.runDiffMetric">{t('rundiff.metric')}</WithHelp>
          </p>
          {metric ? (
            <>
              <p className="mt-1 text-sm text-ink-700 dark:text-ink-200">
                <span data-i18n-ignore>{metric.metric}</span>
              </p>
              <p className="mt-1 font-mono text-sm">
                {diffValue(metric.old)} → {diffValue(metric.new)}
              </p>
              <p className="mt-1 flex flex-wrap items-center gap-2 text-sm">
                <span className="font-mono">{signed(metric.delta)}</span>
                {metric.relative != null ? (
                  <span className="text-ink-500 dark:text-ink-400">({formatPercent(metric.relative)})</span>
                ) : null}
                <span className={`pill-${directionTone(metric.direction)}`}>{t(`rundiff.direction.${metric.direction}`)}</span>
              </p>
            </>
          ) : (
            <p className="mt-1 text-sm text-ink-500 dark:text-ink-400">{t('rundiff.metricNone')}</p>
          )}
        </div>
        <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
          <p className="flex items-center gap-1 text-xs font-medium text-ink-500 dark:text-ink-400">
            <WithHelp id="runs.runDiffImpact">{t('rundiff.impact')}</WithHelp>
          </p>
          {diff.identical || diff.impact.length === 0 ? (
            <p className="mt-1 text-sm text-ink-600 dark:text-ink-300">{t('rundiff.identical')}</p>
          ) : (
            <>
              <ol className="mt-1 list-decimal space-y-1 pl-5 text-sm text-ink-800 dark:text-ink-100">
                {diff.impact.map((i) => (
                  <li key={i.area}>
                    <strong>{t(`rundiff.area.${i.area}`)}</strong>
                    {': '}
                    <span data-i18n-ignore>{i.summary}</span>
                  </li>
                ))}
              </ol>
              {diff.impact_is_heuristic ? (
                <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">{t('rundiff.heuristic')}</p>
              ) : null}
            </>
          )}
        </div>
      </div>

      {areas.includes('dataset') ? (
        <Section area="dataset">
          <ul className="space-y-1 text-sm text-ink-800 dark:text-ink-100">
            {diff.dataset.source_changed ? <li>{t('rundiff.dataset.source')}</li> : null}
            {diff.dataset.version_changed ? <li>{t('rundiff.dataset.version')}</li> : null}
            {diff.dataset.rows ? (
              <li>
                {t('rundiff.dataset.rows', {
                  old: formatInteger(diff.dataset.rows.old),
                  new: formatInteger(diff.dataset.rows.new),
                })}
              </li>
            ) : null}
            {diff.dataset.null_rate ? (
              <li>
                {t('rundiff.dataset.nulls', {
                  old: formatPercent(diff.dataset.null_rate.old),
                  new: formatPercent(diff.dataset.null_rate.new),
                })}
              </li>
            ) : null}
            {!diff.dataset.stats_available ? (
              <li className="text-ink-500 dark:text-ink-400">{t('rundiff.dataset.noStats')}</li>
            ) : null}
          </ul>
          {diff.dataset.columns.length > 0 ? (
            <Table
              label={t('rundiff.area.dataset')}
              head={[t('rundiff.col.column'), t('rundiff.col.meanBase'), t('rundiff.col.meanOther'), t('rundiff.col.stdBase'), t('rundiff.col.stdOther')]}
              rows={diff.dataset.columns.map((c) => [
                c.column,
                diffValue(c.mean.old),
                diffValue(c.mean.new),
                diffValue(c.std.old),
                diffValue(c.std.new),
              ])}
            />
          ) : null}
        </Section>
      ) : null}

      {areas.includes('features') ? (
        <Section area="features">
          {diff.features.added.length > 0 ? (
            <p className="text-sm">
              <strong>{t('rundiff.features.added')}</strong>{' '}
              <span className="font-mono text-xs" data-i18n-ignore>
                {diff.features.added.join(', ')}
              </span>
            </p>
          ) : null}
          {diff.features.removed.length > 0 ? (
            <p className="text-sm">
              <strong>{t('rundiff.features.removed')}</strong>{' '}
              <span className="font-mono text-xs" data-i18n-ignore>
                {diff.features.removed.join(', ')}
              </span>
            </p>
          ) : null}
          {!diff.features.column_list_available ? (
            <p className="text-xs text-ink-500 dark:text-ink-400">{t('rundiff.features.approx')}</p>
          ) : null}
          {diff.features.type_settings.count > 0 ? (
            <MappingTable diff={diff.features.type_settings} label={t('rundiff.features.types')} />
          ) : null}
        </Section>
      ) : null}

      {areas.includes('hyperparameters') ? (
        <Section area="hyperparameters">
          <MappingTable diff={diff.hyperparameters} label={t('rundiff.area.hyperparameters')} />
        </Section>
      ) : null}

      {areas.includes('config') ? (
        <Section area="config">
          <MappingTable diff={diff.config} label={t('rundiff.area.config')} />
        </Section>
      ) : null}

      {areas.includes('seed') ? (
        <Section area="seed">
          <p className="text-sm font-mono">
            {diffValue(diff.seed.old)} → {diffValue(diff.seed.new)}
          </p>
        </Section>
      ) : null}
    </div>
  );
}

/** The diff of two runs (base to other): loading, error and the result. Nothing to pick. */
export function RunDiffView({ baseId, otherId }: { baseId: string; otherId: string }) {
  const { t } = useTranslation('runs');
  const diff = useQuery({
    queryKey: ['runs', baseId, 'diff', otherId],
    queryFn: () => runInsightsApi.diff(baseId, otherId),
    enabled: !!baseId && !!otherId,
  });
  return (
    <div aria-live="polite">
      {diff.isLoading ? <p className="text-sm text-ink-500">{t('rundiff.loading')}</p> : null}
      {diff.isError ? (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(diff.error)}
        </p>
      ) : null}
      {diff.data ? <DiffBody diff={diff.data} /> : null}
    </div>
  );
}

export function RunDiffPanel({ runId, experimentId, defaultOtherId }: RunDiffPanelProps) {
  const { t } = useTranslation('runs');
  const [other, setOther] = useState(defaultOtherId ?? '');
  const [swapped, setSwapped] = useState(false);
  const siblings = useQuery({
    queryKey: ['experiments', experimentId, 'runs'],
    queryFn: () => runsApi.listForExperiment(experimentId as string),
    enabled: !!experimentId,
  });
  const choices = (siblings.data ?? []).filter((r) => r.id !== runId);
  const base = swapped ? other : runId;
  const against = swapped ? runId : other;

  return (
    <Card header={<WithHelp id="runs.runDiff">{t('rundiff.title')}</WithHelp>}>
      <p className="text-sm text-ink-600 dark:text-ink-300">{t('rundiff.lead')}</p>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <HelpField label={t('rundiff.pick')} help="runs.runDiffBase">
          {(id) => (
            <select
              id={id}
              className="input min-w-[16rem]"
              value={other}
              onChange={(e) => setOther(e.target.value)}
              disabled={choices.length === 0}
            >
              <option value="">{t('rundiff.pickPlaceholder')}</option>
              {choices.map((r) => (
                <option key={r.id} value={r.id}>
                  {`${formatDateTime(r.started_at ?? r.created_at)} · ${r.status} · ${r.id.slice(0, 6)}`}
                </option>
              ))}
            </select>
          )}
        </HelpField>
        <Button icon={ArrowRightLeft} onClick={() => setSwapped((s) => !s)} disabled={!other}>
          {t('rundiff.swap')}
        </Button>
      </div>
      {experimentId && siblings.isSuccess && choices.length === 0 ? (
        <p className="mt-3 text-sm text-ink-500 dark:text-ink-400">{t('rundiff.noOthers')}</p>
      ) : null}
      {other ? (
        <p className="mt-3 text-xs text-ink-500 dark:text-ink-400">
          {t('rundiff.legend', { base: base.slice(0, 6), other: against.slice(0, 6) })}
        </p>
      ) : null}
      {other ? (
        <div className="mt-4">
          <RunDiffView baseId={base} otherId={against} />
        </div>
      ) : null}
    </Card>
  );
}
