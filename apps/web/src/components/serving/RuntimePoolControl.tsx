/** A serving runtime on a compute pool: pick a pool meant for serving, run the runtime there or take it off. */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { computePoolsApi } from '@/api/endpoints';
import { restGapsApi } from '@/api/restGaps';
import type { ServingRuntime } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';

export function RuntimePoolControl({
  runtime,
  wsId,
  onChanged,
}: {
  runtime: ServingRuntime;
  wsId: string;
  onChanged: () => void;
}) {
  const { t } = useTranslation('restgaps');
  const overview = useQuery({
    queryKey: ['compute', wsId, 'overview'],
    queryFn: () => computePoolsApi.overview(wsId),
    retry: false,
  });
  const pools = (overview.data?.pools ?? []).filter((p) => p.purposes.includes('serving'));
  const current = runtime.compute_pool_id ?? '';
  const [pick, setPick] = useState(current);
  const run = useMutation({
    mutationFn: () => restGapsApi.deployServing(wsId, runtime.id, pick),
    onSuccess: onChanged,
  });
  const remove = useMutation({
    mutationFn: () => restGapsApi.undeployServing(wsId, runtime.id),
    onSuccess: () => {
      setPick('');
      onChanged();
    },
  });
  // No Kubernetes pools to offer (or none reachable): leave the runtime card as it was.
  if (overview.isPending || overview.isError || (pools.length === 0 && !current)) return null;
  const placed = pools.find((p) => p.id === current);
  const err = run.error ?? remove.error;
  return (
    <div className="space-y-1.5" data-testid="runtime-pool">
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex items-center gap-1 text-xs font-medium text-ink-700 dark:text-ink-200">
          {t('pool.label')}
          <HelpTip id="platform.servingPool" />
        </span>
        <div className="w-56 max-w-full">
          <Select
            aria-label={t('pool.label')}
            value={pick}
            onChange={setPick}
            options={[{ value: '', label: t('pool.pick') }, ...pools.map((p) => ({ value: p.id, label: p.name }))]}
          />
        </div>
        <Button disabled={!pick || pick === current || run.isPending} onClick={() => run.mutate()}>
          {t('pool.run')}
        </Button>
        {current ? (
          <Button variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t('pool.remove')}
          </Button>
        ) : null}
      </div>
      <p className="text-xs text-ink-500">{current ? t('pool.running', { name: placed?.name ?? current }) : t('pool.idle')}</p>
      {err ? (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          {errorMessage(err)}
        </p>
      ) : null}
    </div>
  );
}
