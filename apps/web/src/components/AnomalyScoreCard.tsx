/**
 * Results screen of an anomaly-detection run: the anomaly-score distribution
 * of one trained detector. Anomaly detectors have no ranking metric, so the
 * chart (computed by the API from the trained model and the run's data) is
 * what summarises a trial. Nothing is drawn without real scores.
 */

import { useQuery } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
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

  if (!trialId) return null;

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
        error={plot.error ?? undefined}
        onRetry={() => void plot.refetch()}
        height={300}
        hideToolbar
      />
    </Card>
  );
}
