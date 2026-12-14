/** Live rendering of one report block from the current data of its runs. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { trackingReportsApi, type CompareData, type ReportBlock } from '@/api/trackingReports';
import { Markdown } from '@/components/Markdown';
import {
  MetricCharts,
  ParallelView,
  ParamsDiffTable,
  RunLegend,
  ScatterView,
  ValuesTable,
} from '@/components/tracking/compare/compareViews';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';

/** Compare payload of the block's runs (1 to 20; same cache as the compare page). */
// eslint-disable-next-line react-refresh/only-export-components
export function useBlockData(runIds: readonly string[]) {
  return useQuery({
    queryKey: ['tracking-compare', runIds.join(',')],
    queryFn: () => trackingReportsApi.compare([...runIds]),
    enabled: runIds.length > 0,
  });
}

export function BlockBody({ block, d }: { block: Exclude<ReportBlock, { type: 'markdown' }>; d: CompareData }) {
  const { t } = useTranslation('reports');
  switch (block.type) {
    case 'chart':
      return block.metric ? (
        <MetricCharts d={d} keys={[block.metric]} x={block.x} smoothing={block.smoothing} logY={block.log_y} />
      ) : (
        <p className="text-sm text-ink-500">{t('blocks.pickMetric')}</p>
      );
    case 'table':
      return <ValuesTable d={d} columns={block.columns} />;
    case 'params_diff':
      return <ParamsDiffTable d={d} onlyDiff />;
    case 'scatter':
      return <ScatterView d={d} x={block.x} y={block.y} />;
    case 'parallel':
      return <ParallelView d={d} columns={block.columns} />;
  }
}

export function ReportBlockView({ block }: { block: ReportBlock }) {
  const { t } = useTranslation('reports');
  const runIds = block.type === 'markdown' ? [] : block.run_ids;
  const data = useBlockData(runIds);
  if (block.type === 'markdown')
    return block.text.trim() ? (
      <Markdown source={block.text} />
    ) : (
      <p className="text-sm text-ink-500">{t('blocks.emptyText')}</p>
    );
  if (runIds.length === 0) return <p className="text-sm text-ink-500">{t('blocks.noRuns')}</p>;
  if (data.isLoading) return <p className="text-sm text-ink-500">{t('states.loading')}</p>;
  if (data.isError || !data.data) return <RetryErrorCard error={data.error} onRetry={() => void data.refetch()} />;
  return (
    <div className="space-y-2">
      <div className="text-xs text-ink-600 dark:text-ink-300">
        <RunLegend d={data.data} linkRuns={false} />
      </div>
      <BlockBody block={block} d={data.data} />
    </div>
  );
}
