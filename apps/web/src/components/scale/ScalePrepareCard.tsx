/** Run a data-prep recipe over large copies (out of core) and register the result as a data source. */

import { useState } from 'react';
import { useMutation, useQueries, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import type { Recipe } from '@/api/dataprep';
import { errorMessage, localizeCode } from '@/api/errors';
import { scaleApi, scaleKeys } from '@/api/scale';
import { HelpField } from '@/components/HelpField';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900';

export function ScalePrepareCard({
  workspaceId,
  recipe,
  canWrite,
  complete,
}: {
  workspaceId: string;
  recipe: Recipe;
  canWrite: boolean;
  complete: boolean;
}) {
  const { t } = useTranslation('data');
  const [name, setName] = useState('');
  const [outId, setOutId] = useState<string | null>(null);
  const sources = useQueries({
    queries: recipe.inputs.map((i) => ({
      queryKey: scaleKeys.source(i.data_source_id),
      queryFn: () => scaleApi.source(i.data_source_id),
      retry: false,
    })),
  });
  const allLarge = recipe.inputs.length > 0 && sources.every((s) => !!s.data?.active);
  const firstId = sources[0]?.data?.active?.id;
  const run = useMutation({
    mutationFn: () => scaleApi.prepare(firstId!, { recipe, ...(name.trim() ? { name: name.trim() } : {}) }),
    onSuccess: (d) => setOutId(d.id),
  });
  const out = useQuery({
    queryKey: scaleKeys.dataset(outId ?? ''),
    queryFn: () => scaleApi.dataset(outId!),
    enabled: !!outId,
    refetchInterval: (q) => (q.state.data && ['ready', 'failed'].includes(q.state.data.status) ? false : 2000),
  });
  const register = useMutation({ mutationFn: () => scaleApi.register(outId!, name.trim()) });
  if (!allLarge || !canWrite) return null;
  const d = out.data;
  return (
    <Card header={<WithHelp id="data.scalePrepareRecipe">{t('scale.prepareRecipe.title')}</WithHelp>}>
      <div className="space-y-3 text-sm text-ink-700 dark:text-ink-200">
        <p>{t('scale.prepareRecipe.lead')}</p>
        <HelpField label={t('scale.prepareRecipe.name')} help="data.scaleRegister">
          {(id) => <input id={id} className={INPUT} value={name} onChange={(e) => setName(e.target.value)} />}
        </HelpField>
        <Button variant="primary" disabled={!complete || run.isPending || !!outId} onClick={() => run.mutate()}>
          {t('scale.prepareRecipe.run')}
        </Button>
        {run.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {errorMessage(run.error)}
          </p>
        ) : null}
        {d && (d.status === 'queued' || d.status === 'running') ? (
          <p role="status">
            {t('scale.building', {
              rows: formatInteger(d.progress?.rows ?? 0),
              partitions: formatInteger(d.progress?.partitions ?? 0),
            })}
          </p>
        ) : null}
        {d?.status === 'failed' && d.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {localizeCode(d.error.code, d.error.params, d.error.message)}
          </p>
        ) : null}
        {d?.status === 'ready' ? (
          <div className="space-y-2">
            <p role="status">{t('scale.prepareRecipe.ready', { rows: formatInteger(d.rows) })}</p>
            {register.data ? (
              <Link className="text-accent-600 underline" to={`/workspaces/${workspaceId}/datasets/${register.data.id}`}>
                {t('scale.prepareRecipe.open', { name: register.data.name })}
              </Link>
            ) : (
              <Button disabled={!name.trim() || register.isPending} onClick={() => register.mutate()}>
                {t('scale.register')}
              </Button>
            )}
            {register.error ? (
              <p role="alert" className="text-red-600 dark:text-red-400">
                {errorMessage(register.error)}
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
