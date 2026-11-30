/** "Built from" card of a dataset page: inputs, status, recompute, and what is built from it. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Loader2, Pencil, RefreshCw } from 'lucide-react';
import { dataPrepApi } from '@/api/dataprep';
import { errorMessage } from '@/api/errors';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { ErrorLine, WarningLine } from './StepCard';
import { useTt } from './StepForms';

export function DerivationCard({
  wsId,
  dataSourceId,
  canWrite,
}: {
  wsId: string;
  dataSourceId: string;
  canWrite: boolean;
}) {
  const tt = useTt();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ['derivation', dataSourceId],
    queryFn: () => dataPrepApi.derivation(dataSourceId),
    enabled: !!dataSourceId,
    // A build runs in the background: look again until it ends.
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === 'building' || s === 'draft' ? 2000 : false;
    },
  });
  const recompute = useMutation({
    mutationFn: () => dataPrepApi.recompute(dataSourceId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['derivation', dataSourceId] });
      qc.invalidateQueries({ queryKey: ['data-source', dataSourceId] });
      qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
    },
  });
  // Once a build ends, the dataset's own page data is new.
  const status = q.data?.status;
  const d = q.data;
  if (!d) return null;
  if (!d.derived && d.dependents.length === 0) return null;
  const busy = status === 'building' || status === 'draft' || recompute.isPending;
  return (
    <Card
      header={
        <>
          <span>{d.derived ? tt('prepare.derived.title') : tt('prepare.derived.usedBy')}</span>
          <HelpTip id="data.derivedDataset" />
          {d.stale && !busy && <span className="pill-warn ml-auto">{tt('prepare.derived.stale')}</span>}
          {busy && (
            <span className="ml-auto inline-flex items-center gap-1.5 text-[12px] font-normal text-ink-500" role="status">
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> {tt('prepare.derived.building')}
            </span>
          )}
        </>
      }
    >
      <div className="space-y-3 text-[13px]">
        {d.derived && (
          <>
            <ul className="space-y-1.5" aria-label={tt('prepare.derived.inputsAria')}>
              {(d.inputs ?? []).map((i) => (
                <li key={i.alias} className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  {i.exists ? (
                    <Link className="font-medium text-accent-700 hover:underline dark:text-accent-300" to={`/workspaces/${wsId}/datasets/${i.data_source_id}`}>
                      {i.name}
                    </Link>
                  ) : (
                    <span className="font-medium text-ink-500 line-through">{i.name}</span>
                  )}
                  <span className="text-[12px] text-ink-500 dark:text-ink-400">
                    {i.exists
                      ? i.rows != null
                        ? tt('prepare.derived.rows', { count: i.rows, formatted: formatInteger(i.rows) })
                        : ''
                      : tt('prepare.derived.deleted')}
                  </span>
                  {i.changed && <span className="pill-warn">{tt('prepare.derived.changed')}</span>}
                </li>
              ))}
            </ul>
            {d.steps && d.steps.length > 0 && (
              <p className="text-[12px] text-ink-500 dark:text-ink-400">
                {d.steps.map((s) => `${tt(`prepare.ops.${s.op}.name`)} (${formatInteger(s.rows_out)})`).join(' → ')}
              </p>
            )}
            {d.computed_at && (
              <p className="text-[12px] text-ink-500 dark:text-ink-400">
                {tt('prepare.derived.computed', { when: formatDateTime(d.computed_at) })}
                {d.auto_recompute ? ` · ${tt('prepare.derived.auto')}` : ''}
              </p>
            )}
            {status === 'failed' && d.error && <ErrorLine e={d.error} />}
            {(d.warnings ?? []).length > 0 && (
              <ul className="space-y-1.5" aria-label={tt('prepare.warnings')}>
                {(d.warnings ?? []).map((w, i) => (
                  <WarningLine key={`${w.code}-${i}`} w={w} />
                ))}
              </ul>
            )}
            {canWrite && (
              <div className="flex flex-wrap gap-2">
                <Link
                  to={`/workspaces/${wsId}/prepare/${dataSourceId}`}
                  className="inline-flex items-center gap-[7px] rounded-[9px] border border-ink-200 bg-white px-[13px] py-[7px] text-[13px] font-medium text-ink-800 hover:bg-ink-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100 dark:hover:bg-ink-800"
                >
                  <Pencil className="h-4 w-4" aria-hidden /> {tt('prepare.derived.edit')}
                </Link>
                <Button icon={RefreshCw} disabled={busy} onClick={() => recompute.mutate()}>
                  {tt('prepare.derived.recompute')}
                </Button>
              </div>
            )}
            {recompute.isError && <p role="alert" className="text-[12.5px] text-red-700 dark:text-red-300">{errorMessage(recompute.error)}</p>}
          </>
        )}
        {d.dependents.length > 0 && (
          <div>
            <div className="mb-1 text-[12px] font-medium text-ink-600 dark:text-ink-300">{tt('prepare.derived.builtOnThis')}</div>
            <ul className="flex flex-wrap gap-x-3 gap-y-1">
              {d.dependents.map((x) => (
                <li key={x.id}>
                  <Link className="text-accent-700 hover:underline dark:text-accent-300" to={`/workspaces/${wsId}/datasets/${x.id}`}>
                    {x.name}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Card>
  );
}
