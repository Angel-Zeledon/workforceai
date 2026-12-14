/**
 * Compare two runs of one pipeline: the best model of each, metric by metric.
 * For "I changed the algorithms and trained again: did it get better?".
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { RunDiffView } from '@/components/rundiff/RunDiffPanel';
import type { Run } from '@/api/types';
import { Select } from '@/components/ui/Select';
import { WithHelp } from '@/components/ui/HelpTip';
import { runNumber, useRunLabels } from '@/components/runLabels';
import { formatDecimal, EMPTY_VALUE } from '@/i18n/format';
import { isLowerBetter } from '@/pages/runResults.helpers';
import { useRunResults } from '@/pages/useRunResults';

export function RunsComparePanel({
  runs,
  runId,
}: {
  /** Runs of the pipeline, newest first. */
  runs: readonly Run[];
  /** The run on screen: always one side. */
  runId: string;
}) {
  const { t } = useTranslation('studio');
  const others = runs.filter((r) => r.status === 'succeeded' && r.id !== runId);
  const [otherId, setOtherId] = useState<string>(others[0]?.id ?? '');
  const selectId = useId();
  if (others.length === 0) {
    return (
      <p data-testid="runs-compare-empty" className="text-[13px] text-ink-600 dark:text-ink-300">
        {t('runsCompare.needTwo')}
      </p>
    );
  }
  const otherShown = others.find((r) => r.id === otherId) ?? others[0]!;
  const label = (r: Run | undefined) =>
    r
      ? [
          t('runPicker.run', { n: runNumber(runs, r.id) ?? '' }),
          r.pipeline_spec_version != null ? t('list.version', { version: r.pipeline_spec_version }) : null,
        ]
          .filter(Boolean)
          .join(' · ')
      : '';
  return (
    <div className="space-y-4" data-testid="runs-compare">
      <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('runsCompare.lead')}</p>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={selectId} className="text-[13px] text-ink-600 dark:text-ink-300">
          {t('runsCompare.with')}
        </label>
        <Select
          id={selectId}
          className="w-full sm:w-[260px]"
          value={otherShown.id}
          onChange={setOtherId}
          options={others.map((r) => ({ value: r.id, label: label(r) }))}
        />
      </div>
      {(() => {
        // Older on the left, newer on the right: the change reads as "what the new one did".
        const mine = runs.find((r) => r.id === runId);
        const olderFirst = (runNumber(runs, otherShown.id) ?? 0) < (runNumber(runs, runId) ?? 0);
        const [first, second] = olderFirst ? [otherShown, mine] : [mine, otherShown];
        return (
          <>
            <Sides a={first!.id} b={second!.id} nameA={label(first)} nameB={label(second)} />
            <RunDiffSection baseId={first!.id} otherId={second!.id} />
          </>
        );
      })()}
    </div>
  );
}

/** What changed between the two runs (dataset, features, settings, seed) and how the metric moved. */
function RunDiffSection({ baseId, otherId }: { baseId: string; otherId: string }) {
  const { t } = useTranslation('runs');
  return (
    <section className="space-y-2" aria-labelledby="runs-diff-title" data-testid="runs-diff">
      <h3 id="runs-diff-title" className="flex items-center gap-1 text-sm font-semibold text-ink-900 dark:text-ink-50">
        <WithHelp id="runs.runDiff">{t('rundiff.whatChanged')}</WithHelp>
      </h3>
      <RunDiffView baseId={baseId} otherId={otherId} />
    </section>
  );
}

function Sides({ a, b, nameA, nameB }: { a: string; b: string; nameA: string; nameB: string }) {
  const { t } = useTranslation('studio');
  const A = useRunResults(a);
  const B = useRunResults(b);
  const { metricName, bestName } = useRunLabels();
  if (A.trials.isLoading || B.trials.isLoading) {
    return (
      <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
        {t('states.loading', { ns: 'common' })}
      </p>
    );
  }
  const keys = [
    ...new Set([
      ...(A.best ? Object.keys(A.best.metrics) : []),
      ...(B.best ? Object.keys(B.best.metrics) : []),
    ]),
  ];
  const count = (d: typeof A) => d.items.filter((x) => !x.is_baseline && x.status === 'succeeded').length;
  const bestOf = (d: typeof A) =>
    d.best ? (bestName(d.best.model_id, d.best.name) ?? d.nameOf(d.best)) : EMPTY_VALUE;
  return (
    <div className="overflow-x-auto rounded-[12px] border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
      <table className="w-full text-[13px]">
        <thead>
          <tr className="border-b border-[#ececef] text-left text-ink-500 dark:border-ink-800 dark:text-ink-400">
            <th className="px-3 py-2 font-medium">{t('runsCompare.metric')}</th>
            <th className="px-3 py-2 font-medium" data-testid="runs-compare-a">
              {nameA}
            </th>
            <th className="px-3 py-2 font-medium" data-testid="runs-compare-b">
              {nameB}
            </th>
            <th className="px-3 py-2 font-medium">{t('runsCompare.change')}</th>
          </tr>
        </thead>
        <tbody>
          <tr className="border-b border-[#f1f1f3] dark:border-ink-800">
            <td className="px-3 py-2 text-ink-600 dark:text-ink-300">{t('runsCompare.bestModel')}</td>
            <td className="px-3 py-2 font-medium">{bestOf(A)}</td>
            <td className="px-3 py-2 font-medium">{bestOf(B)}</td>
            <td className="px-3 py-2" />
          </tr>
          <tr className="border-b border-[#f1f1f3] dark:border-ink-800">
            <td className="px-3 py-2 text-ink-600 dark:text-ink-300">{t('runsCompare.models')}</td>
            <td className="px-3 py-2 tabular-nums">{count(A)}</td>
            <td className="px-3 py-2 tabular-nums">{count(B)}</td>
            <td className="px-3 py-2" />
          </tr>
          {keys.map((k) => {
            const va = A.best?.metrics[k];
            const vb = B.best?.metrics[k];
            const delta = typeof va === 'number' && typeof vb === 'number' ? vb - va : null;
            const lower = isLowerBetter(k, B.cards);
            const better = delta === null || delta === 0 ? null : lower ? delta < 0 : delta > 0;
            return (
              <tr key={k} className="border-b border-[#f1f1f3] last:border-0 dark:border-ink-800">
                <td className="px-3 py-2 text-ink-600 dark:text-ink-300">{metricName(k)}</td>
                <td className="px-3 py-2 tabular-nums">{va != null ? formatDecimal(va, 4) : EMPTY_VALUE}</td>
                <td className="px-3 py-2 tabular-nums">{vb != null ? formatDecimal(vb, 4) : EMPTY_VALUE}</td>
                <td
                  className={`px-3 py-2 tabular-nums ${
                    better === null
                      ? 'text-ink-500'
                      : better
                        ? 'text-success-700 dark:text-success-400'
                        : 'text-danger-700 dark:text-danger-400'
                  }`}
                >
                  {delta === null ? EMPTY_VALUE : `${delta > 0 ? '+' : ''}${formatDecimal(delta, 4)}`}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
