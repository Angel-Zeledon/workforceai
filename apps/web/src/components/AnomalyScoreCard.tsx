/**
 * Results screen of an anomaly-detection run: the anomaly-score distribution
 * of one trained detector. Anomaly detectors have no ranking metric, so the
 * chart (computed by the API from the trained model and the run's data) is
 * what summarises a trial. Nothing is drawn without real scores.
 */

import { useQuery } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { errorMessage } from '@/api/client';
import { runsApi } from '@/api/endpoints';
import type { PlotEnvelope } from '@/api/types';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { Select } from '@/components/ui/Select';

export interface AnomalyScoreTrial {
  id: string;
  status: string;
  has_artifact: boolean;
}

export interface AnomalyScoreCardProps {
  runId: string;
  trials: AnomalyScoreTrial[];
  nameOf: (trial: AnomalyScoreTrial) => string;
}

export function AnomalyScoreCard({ runId, trials, nameOf }: AnomalyScoreCardProps) {
  const ready = trials.filter((t) => t.status === 'succeeded' && t.has_artifact);
  const [picked, setPicked] = useState<string | null>(null);
  const trialId = ready.some((t) => t.id === picked) ? picked : (ready[0]?.id ?? null);

  const plot = useQuery<PlotEnvelope, Error>({
    queryKey: ['runs', runId, 'trials', trialId, 'plots', 'score_distribution'],
    queryFn: () => runsApi.trialPlot(runId, trialId!, 'score_distribution'),
    enabled: !!trialId,
    staleTime: 60_000,
    retry: false,
  });
  // The card has its own title; drop the figure's.
  const figure = useMemo(() => {
    const fig = plot.data?.figure;
    if (!fig) return fig;
    const layout = { ...(fig.layout ?? {}) } as Record<string, unknown>;
    delete layout.title;
    return { ...fig, layout };
  }, [plot.data]);

  // Show the API's own explanation (e.g. inline-data runs cannot be re-scored).
  const error = useMemo(
    () => (plot.error ? new Error(errorMessage(plot.error)) : undefined),
    [plot.error],
  );
  const rowsScored = plot.data?.rows_scored;
  const rowsTotal = plot.data?.rows_total;

  if (!trialId) {
    return (
      <Card header={<span>Anomaly score distribution</span>}>
        <p className="text-sm text-ink-500">
          No detector has a saved model yet, so there are no scores to show.
        </p>
      </Card>
    );
  }

  return (
    <Card
      header={
        <>
          <span>Anomaly score distribution</span>
          <InfoTooltip label="About the anomaly score distribution">
            Every training row scored by the selected detector. Higher scores are more unusual;
            the dashed line is the threshold above which rows are flagged as anomalies.
          </InfoTooltip>
          {ready.length > 1 && (
            <div className="ml-auto w-48 font-normal">
              <Select
                aria-label="Detector"
                value={trialId}
                onChange={setPicked}
                options={ready.map((t) => ({ value: t.id, label: nameOf(t) }))}
              />
            </div>
          )}
        </>
      }
    >
      <PlotlyFigure
        figure={figure}
        loading={plot.isLoading}
        error={error}
        onRetry={() => void plot.refetch()}
        height={300}
        hideToolbar
      />
      {rowsScored != null && rowsTotal != null && rowsScored < rowsTotal && (
        <p className="mt-2 text-[12px] text-ink-500">
          Scores of a random sample of {rowsScored.toLocaleString()} of{' '}
          {rowsTotal.toLocaleString()} rows.
        </p>
      )}
    </Card>
  );
}
