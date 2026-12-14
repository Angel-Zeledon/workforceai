/**
 * /workspaces/:wsId/projects/:projectId/tracking/compare?runs=a,b,c: 2 to 20
 * runs logged from code side by side: params that differ, final metrics with
 * the best run marked, metric curves overlaid, parallel coordinates, a
 * scatter of any two params / metrics, confusion matrices and system metrics.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { MAX_COMPARE_RUNS, trackingReportsApi, type CompareData } from '@/api/trackingReports';
import {
  AxisChecklist,
  AxisSelect,
  ConfusionCompare,
  FinalMetricsTable,
  MetricCharts,
  ParallelView,
  ParamsDiffTable,
  RunLegend,
  ScatterView,
} from '@/components/tracking/compare/compareViews';
import { buildAxes, defaultParallelColumns, isSystemKey, runIdsOf } from '@/components/tracking/compare/compareData';
import { Tabs } from '@/components/ui/Tabs';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';

type Tab = 'params' | 'metrics' | 'parallel' | 'scatter' | 'confusion' | 'system';

export function TrackingCompare() {
  const { t } = useTranslation('reports');
  const { wsId = '', projectId = '' } = useParams<{ wsId: string; projectId: string }>();
  const [search] = useSearchParams();
  const all = runIdsOf(search);
  const ids = all.slice(0, MAX_COMPARE_RUNS);
  const [tab, setTab] = useState<Tab>('params');
  const back = `/workspaces/${wsId}/projects/${projectId}/runs`;

  const cmp = useQuery({
    queryKey: ['tracking-compare', ids.join(',')],
    queryFn: () => trackingReportsApi.compare(ids),
    enabled: ids.length >= 2,
  });

  if (ids.length < 2)
    return (
      <div className="space-y-4">
        <PageHeader title={t('compare.title')} />
        <p className="text-sm text-ink-500">
          {t('compare.pick')}{' '}
          <Link to={back} className="text-accent-600 hover:underline dark:text-accent-400">
            {t('compare.allRuns')}
          </Link>
        </p>
      </div>
    );
  if (cmp.isLoading) return <p className="py-6 text-sm text-ink-500">{t('states.loading')}</p>;
  if (cmp.isError || !cmp.data) return <RetryErrorCard error={cmp.error} onRetry={() => void cmp.refetch()} />;

  return (
    <div className="space-y-6">
      <PageHeader title={t('compare.title')} meta={<RunLegend d={cmp.data} />} />
      {all.length > MAX_COMPARE_RUNS && (
        <p role="status" className="text-sm text-ink-500">
          {t('compare.tooMany', { max: MAX_COMPARE_RUNS })}
        </p>
      )}
      <CompareTabs d={cmp.data} tab={tab} onTab={setTab} />
    </div>
  );
}

function CompareTabs({ d, tab, onTab }: { d: CompareData; tab: Tab; onTab: (t: Tab) => void }) {
  const { t } = useTranslation('reports');
  const hasConfusion = d.runs.some((r) => (r.confusion_matrices ?? []).length > 0);
  const systemKeys = Object.keys(d.series).filter(isSystemKey);
  const hasSystem = systemKeys.length > 0 || d.runs.some((r) => (r.system_metrics ?? []).length > 0);

  return (
    <Tabs
      aria-label={t('compare.tabsAria')}
      value={tab}
      onChange={onTab}
      tabs={[
        { value: 'params', label: t('compare.tabs.params') },
        { value: 'metrics', label: t('compare.tabs.metrics') },
        { value: 'parallel', label: t('compare.tabs.parallel') },
        { value: 'scatter', label: t('compare.tabs.scatter') },
        { value: 'confusion', label: t('compare.tabs.confusion'), disabled: !hasConfusion },
        { value: 'system', label: t('compare.tabs.system'), disabled: !hasSystem },
      ]}
    >
      {tab === 'params' && <ParamsTab d={d} />}
      {tab === 'metrics' && <MetricsTab d={d} />}
      {tab === 'parallel' && <ParallelTab d={d} />}
      {tab === 'scatter' && <ScatterTab d={d} />}
      {tab === 'confusion' && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold">
            <WithHelp id="workspace.trkConfusion">{t('compare.tabs.confusion')}</WithHelp>
          </h2>
          <ConfusionCompare d={d} />
        </section>
      )}
      {tab === 'system' && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold">
            <WithHelp id="workspace.trkSystem">{t('compare.tabs.system')}</WithHelp>
          </h2>
          <MetricCharts d={d} keys={systemKeys} />
        </section>
      )}
    </Tabs>
  );
}

function ParamsTab({ d }: { d: CompareData }) {
  const { t } = useTranslation('reports');
  const [onlyDiff, setOnlyDiff] = useState(true);
  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">
          <WithHelp id="runs.trackingParamsDiff">{t('compare.params')}</WithHelp>
        </h2>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} />
          {t('compare.onlyDifferences')}
        </label>
      </div>
      <ParamsDiffTable d={d} onlyDiff={onlyDiff} />
    </section>
  );
}

function MetricsTab({ d }: { d: CompareData }) {
  const { t } = useTranslation('reports');
  const [smoothing, setSmoothing] = useState(0);
  const [logY, setLogY] = useState(false);
  const [x, setX] = useState<'step' | 'time'>('step');
  const keys = Object.keys(d.series).filter((k) => !isSystemKey(k));
  return (
    <div className="space-y-6">
      <section className="space-y-2">
        <h2 className="text-sm font-semibold">
          <WithHelp id="runs.trackingFinalMetrics">{t('compare.finalMetrics')}</WithHelp>
        </h2>
        <FinalMetricsTable d={d} />
      </section>
      {keys.length > 0 && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
            <div>
              <span className="mb-1 block text-xs text-ink-500 dark:text-ink-400">{t('chart.xAxis')}</span>
              <SegmentedControl
                aria-label={t('chart.xAxis')}
                value={x}
                onChange={setX}
                options={[
                  { value: 'step', label: t('chart.xStep') },
                  { value: 'time', label: t('chart.xTime') },
                ]}
              />
            </div>
            <HelpLabel help="workspace.trkSmoothing" label={<span className="mb-1 flex items-center gap-1">
                {t('chart.smoothing')}
                
              </span>} className="text-xs text-ink-500 dark:text-ink-400">
<input
                type="range"
                min={0}
                max={0.95}
                step={0.05}
                value={smoothing}
                aria-label={t('chart.smoothing')}
                onChange={(e) => setSmoothing(Number(e.target.value))}
              />
</HelpLabel>
            <span className="inline-flex items-center gap-1"><label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={logY} onChange={(e) => setLogY(e.target.checked)} />
              {t('chart.logY')}</label><HelpTip id="workspace.trkLogY" /></span>
          </div>
          <MetricCharts d={d} keys={keys} x={x} smoothing={smoothing} logY={logY} />
        </section>
      )}
    </div>
  );
}

function ParallelTab({ d }: { d: CompareData }) {
  const { t } = useTranslation('reports');
  const axes = useMemo(() => buildAxes(d), [d]);
  const [cols, setCols] = useState<string[]>(() => defaultParallelColumns(d));
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold">
        <WithHelp id="workspace.trkParallel">{t('parallel.title')}</WithHelp>
      </h2>
      <AxisChecklist axes={axes} selected={cols} onChange={setCols} legend={t('parallel.axes')} />
      <ParallelView d={d} columns={cols} />
    </section>
  );
}

function ScatterTab({ d }: { d: CompareData }) {
  const { t } = useTranslation('reports');
  const axes = useMemo(() => buildAxes(d), [d]);
  const firstDiff = d.params.find((p) => p.differs)?.key;
  const firstMetric = d.metrics.find((m) => !isSystemKey(m.key))?.key;
  const [x, setX] = useState(firstDiff ? `params.${firstDiff}` : (axes[0]?.id ?? ''));
  const [y, setY] = useState(firstMetric ? `metrics.${firstMetric}` : (axes[1]?.id ?? axes[0]?.id ?? ''));
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold">
        <WithHelp id="workspace.trkScatter">{t('scatter.title')}</WithHelp>
      </h2>
      {axes.length === 0 ? (
        <p className="text-sm text-ink-500">{t('scatter.none')}</p>
      ) : (
        <>
          <div className="flex flex-wrap gap-4">
            <AxisSelect axes={axes} value={x} onChange={setX} label={t('scatter.x')} />
            <AxisSelect axes={axes} value={y} onChange={setY} label={t('scatter.y')} />
          </div>
          <ScatterView d={d} x={x} y={y} />
        </>
      )}
    </section>
  );
}
